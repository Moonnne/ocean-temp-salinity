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
from server.datasets.preprocess import _scan_lock, process_pending, publish_days, write_day

log = logging.getLogger(__name__)
WEEK = timedelta(days=7)
# A local subset cannot tell us which remote levels are nearest. Remember only
# the last verified source-only selection per variable for this UTC window.
_source_checks = {}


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
    for dataset, spec in FIELD_TYPES.items():
        for path in official_method_dir(dataset).glob("*/*_????_??_??.nc"):
            _expire_day(path, spec.variable, today)


def _expire_day(path, variable, today):
    suffix = service.DAY_SUFFIX.search(path.name)
    if suffix is None or path.resolve() != path.absolute():
        return
    try:
        date.fromisoformat(path.parent.name)
        valid = date.fromisoformat(suffix[1].replace("_", "-"))
    except ValueError:
        return
    if valid <= today and path.name == service.daily_name(variable, valid):
        with service.PUBLISH_LOCK:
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
    with service.open_field(path) as ds:
        field = service.validate_field(ds, variable)
        if stamp not in field.time.values:
            return ()
        levels = field.depth.values
        t = int(np.flatnonzero(field.time.values == stamp)[0])
        direct = service.direct_layout(ds, field)
        height = field.sizes["latitude"]
    found = []
    for i, z in enumerate(levels):
        if not np.isclose(targets, z, atol=1e-4, rtol=0).any():
            continue
        # An empty polar strip does not imply an empty layer. Stop at the
        # first finite value, reading at most one chunk-high strip at a time.
        for y in range(0, height, 256):
            band = service.read_cells(path, variable, direct, t, i, slice(y, y+256), slice(None))
            if np.isfinite(band).any():
                found.append(float(z))
                break
    if service.source_version(path) != version:
        raise service.SourceChanged
    return tuple(found)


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
    name = service.daily_name(variable, day)
    if forecast:
        path = official_method_dir(key) / capture.isoformat() / name
    else:
        path = service.SOURCE / key / name
    existing = ()
    refresh = False
    if path.is_file():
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
            if forecast:
                with Dataset(staging, "a") as nc:
                    nc.available_at = datetime.now(UTC).isoformat()
                    nc.source_dataset = remote_id
                publish_days(staging, key, path.parent, batch=capture, refresh=refresh)
            else:
                folder = service.RAW / key
                folder.mkdir(parents=True, exist_ok=True)
                staging.replace(folder / f"{uuid4().hex}.nc")
        if not forecast:
            process_pending()


def sources_complete(key, selection, first, last):
    previous = _source_checks.get(key)
    if not previous or previous[0] != selection:
        return False
    _, targets, stamps = previous
    variable = FIELD_TYPES[key].variable
    for offset in range((last-first).days + 1):
        day = first + timedelta(days=offset)
        path = service.SOURCE / key / service.daily_name(variable, day)
        if day not in stamps or not path.is_file():
            return False
        levels = present_layers(path, service.source_version(path), variable, stamps[day], targets)
        if any(not np.isclose(levels, z, atol=1e-4, rtol=0).any() for z in targets):
            return False
    return True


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
                source_only = requested is None and not config.sync_forecasts
                selection = (service.SOURCE, remote_id, first, last, config.model_dump_json(include={"depths_m"}))
                if source_only and sources_complete(key, selection, first, last):
                    continue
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
                    if source_only:
                        stamps = remote.time.values
                        dates = stamps.astype("datetime64[D]")
                        verified = {day: stamps[dates == np.datetime64(day)][0] for day in days
                                    if np.count_nonzero(dates == np.datetime64(day)) == 1}
                        _source_checks[key] = selection, tuple(targets), verified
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
