"""Synchronize Copernicus daily native layers using the official lazy Python API."""

import argparse
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from netCDF4 import Dataset
import numpy as np
import xarray as xr

from server.config import DepthRange, startup_settings
from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import official_method_dir
from server.datasets.preprocess import _scan_lock, process_pending, write_day

log = logging.getLogger(__name__)
WEEK = timedelta(days=7)


def select_depths(native_depths, selections):
    """Resolve point targets and closed intervals against one product's native levels."""
    levels = np.sort(np.asarray(native_depths, dtype=float))
    selected = set()
    for item in selections:
        if isinstance(item, DepthRange):
            selected.update(levels[(levels >= item.min_m) & (levels <= item.max_m)].tolist())
        else:
            selected.add(float(levels[np.abs(levels - item).argmin()]))
    return sorted(selected)


def expire_forecasts(today):
    """Only remove our valid-day NCs; uploaded source and other producers are separate."""
    legacy = service.DATA / "forecasts" / "copernicus" / "operational"
    pattern = "cmems_forecast_????_??_??.nc"
    for dataset in FIELD_TYPES:
        for path in official_method_dir(dataset).glob(f"*/{pattern}"):
            _expire_day(path, path.parent.name, today)
        for path in legacy.glob(f"*/{dataset}/{pattern}"):
            _expire_day(path, path.parent.parent.name, today)


def _expire_day(path, batch, today):
    if path.resolve() != path.absolute():
        return
    try:
        date.fromisoformat(batch)
        valid = date.fromisoformat(path.stem.removeprefix("cmems_forecast_").replace("_", "-"))
    except ValueError:
        return
    if valid <= today:
        with service.IO_LOCK:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Expiry deferred for %s (%s)", path.name, type(exc).__name__)


@contextmanager
def temporary_nc():
    folder = service.DATA / "downloading"
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


@lru_cache(maxsize=512)
def present_layers(path, version, variable, stamp, targets):
    with service.IO_LOCK, xr.open_dataset(path, engine="netcdf4") as ds:
        field = service.validate_field(ds, variable)
        if stamp not in field.time.values:
            return ()
        return tuple(float(z) for z in field.depth.values
                     if np.isclose(targets, z, atol=1e-4, rtol=0).any()
                     and np.isfinite(field.sel(time=stamp, depth=z).values).any())


def download_layers(staging, remote, stamp, selected):
    """Stage one global plane at a time; a failed layer can be retried independently."""
    count = 0
    valid = set()
    for depth in selected:
        try:
            plane = remote.sel(time=[stamp], depth=[depth]).load()
        except Exception as exc:
            log.warning("Layer unavailable: %s %s %s m (%s)", remote.name, stamp, depth, type(exc).__name__)
            continue
        with service.IO_LOCK:
            if count == 0:
                write_day(staging, plane, None, appendable_depth=True)
            else:
                with Dataset(staging, "a") as nc:
                    nc["depth"][count] = depth
                    nc[remote.name][0, count] = plane.isel(time=0, depth=0).transpose("latitude", "longitude").values
        count += 1
        if np.isfinite(plane.values).any():
            valid.add(depth)
    if count == 0:
        raise OSError("No requested layer could be downloaded")
    return valid


def sync_day(remote, key, remote_id, day, capture, targets, forecast, refresh_hours):
    variable = FIELD_TYPES[key].variable
    times = remote.time.values
    indices = np.flatnonzero(times.astype("datetime64[D]") == np.datetime64(day))
    if len(indices) != 1:
        log.info("Unavailable or ambiguous daily time: %s %s", key, day)
        return
    stamp = times[indices[0]]
    suffix = day.strftime("%Y_%m_%d")
    if forecast:
        path = official_method_dir(key) / capture.isoformat() / f"cmems_forecast_{suffix}.nc"
    else:
        matches = list((service.SOURCE / key).glob(f"*_{suffix}.nc"))
        if len(matches) > 1:
            raise ValueError("Duplicate published day")
        path = matches[0] if matches else None
    existing = ()
    refresh = False
    if path and path.is_file():
        existing = present_layers(path, service.source_version(path), variable, stamp, tuple(targets))
        refresh = forecast and datetime.now(UTC).timestamp()-path.stat().st_mtime >= refresh_hours*3600
    missing = [z for z in targets if not np.isclose(existing, z, atol=1e-4, rtol=0).any()]
    selected = targets if refresh else missing
    if not selected:
        return

    with temporary_nc() as staging:
        valid = download_layers(staging, remote, stamp, selected)
        if refresh and not set(existing).issubset(valid):
            log.info("Incomplete forecast refresh for %s %s; keeping previous snapshot", key, day)
            return
        with service.IO_LOCK:
            if forecast and path.is_file() and not refresh:
                with temporary_nc() as merged:
                    with xr.open_dataset(path, engine="netcdf4") as old, xr.open_dataset(staging, engine="netcdf4") as new:
                        write_day(merged, new[variable], service.validate_field(old, variable))
                    merged.replace(staging)
            if forecast:
                with Dataset(staging, "a") as nc:
                    nc.available_at = datetime.now(UTC).isoformat()
                    nc.source_dataset = remote_id
                path.parent.mkdir(parents=True, exist_ok=True)
                staging.replace(path)
            else:
                folder = service.RAW / key
                folder.mkdir(parents=True, exist_ok=True)
                staging.replace(folder / f"{uuid4().hex}.nc")
        if not forecast:
            process_pending()


def synchronize(config, requested=None, stopping=lambda: False):
    today = datetime.now(UTC).date()
    if requested and requested > today:
        raise ValueError("Manual source synchronization requires today or an earlier UTC date")
    if not config.username or not config.password.get_secret_value():
        raise ValueError("Configure Copernicus credentials before synchronizing")
    import copernicusmarine

    first = requested or today - timedelta(days=config.history_lookback_days)
    last = requested or (today + WEEK if config.sync_forecasts else today)
    service.RAW.mkdir(parents=True, exist_ok=True)
    with _scan_lock(".copernicus-sync.lock") as acquired:
        if not acquired:
            return
        if requested is None:
            expire_forecasts(today)
        failures = 0
        for key, remote_id in config.variables.items():
            if stopping():
                return
            variable = FIELD_TYPES[key].variable
            try:
                with copernicusmarine.open_dataset(
                    dataset_id=remote_id, variables=[variable], username=config.username,
                    password=config.password.get_secret_value(), start_datetime=first.isoformat(),
                    end_datetime=last.isoformat()+"T23:59:59", coordinates_selection_method="inside",
                ) as ds:
                    if "depth" not in ds.coords or not ds[variable].attrs.get("units"):
                        raise ValueError("Missing physical depth or variable units")
                    remote = service.validate_field(ds, variable)
                    targets = select_depths(remote.depth.values, config.depths_m)
                    if not targets:
                        log.warning("No native depth matches the configured ranges for %s", key)
                        continue
                    log.info("Sync %s native depths (m): %s", key, targets)
                    days = [first+timedelta(days=i) for i in range((last-first).days+1)]
                    for day in sorted(days, key=lambda d: (d < today, abs(d-today))):
                        if stopping() or datetime.now(UTC).date() != today:
                            return
                        try:
                            sync_day(remote, key, remote_id, day, today, targets, day > today,
                                     config.forecast_refresh_hours)
                        except Exception as exc:
                            failures += 1
                            log.warning("Sync failed for %s %s (%s)", key, day, type(exc).__name__)
            except Exception as exc:
                failures += 1
                log.warning("Cannot read Copernicus dataset %s (%s)", key, type(exc).__name__)
        return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, help="Backfill a single UTC source date")
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(1 if synchronize(startup_settings().copernicus, parser.parse_args().date) else 0)
