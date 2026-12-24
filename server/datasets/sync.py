"""Synchronize Copernicus daily native layers using the official lazy Python API."""

import argparse
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from uuid import uuid4

from netCDF4 import Dataset
import numpy as np
import xarray as xr

from server.config import DepthRange, startup_settings
from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_catalog import expire_forecasts
from server.datasets.forecast_storage import official_method_dir
from server.datasets.preprocess import _scan_lock, process_pending, publish_days, require_space, write_day

log = logging.getLogger(__name__)
WEEK = timedelta(days=7)
# A local subset cannot tell us which remote levels are nearest. Remember only
# the last verified source-only selection per variable for this UTC window.
_source_checks = {}
# Only successfully read all-NaN planes are deferred. Failed reads retry on the next pass.
_empty_until = {}
EMPTY_RECHECK_SECONDS = 6 * 3600


def missing_layers(path, targets, present, manual=False):
    missing = []
    version = service.source_version(path) if path.is_file() else None
    for z in targets:
        if service.layer_index(present, z) is not None:
            continue
        if manual or _empty_until.get((path, version, z), 0) <= monotonic():
            missing.append(z)
    return missing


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
        if not np.isclose(targets, z, atol=service.DEPTH_ATOL, rtol=0).any():
            continue
        if service.wet_layer(path, version, variable, direct, t, i, height):
            found.append(float(z))
    if service.source_version(path) != version:
        raise service.SourceChanged
    return tuple(found)


NATIVE_OPTIONS = dict(coordinates_selection_method="inside", service="geoseries", chunk_size_limit=1)


def load_native(field, workers):
    """Parallelize network reads within one bounded selection, never NetCDF writes."""
    return field.load(scheduler="threads", num_workers=workers)


def download_layers(staging, remote, stamp, selected, workers):
    """Stage one global plane at a time; a failed layer can be retried independently."""
    count = 0
    valid, empty = set(), set()
    for depth in selected:
        started = monotonic()
        try:
            plane = load_native(remote.sel(time=[stamp], depth=[depth]), workers)
        except Exception as exc:
            log.warning("Layer unavailable: %s %s %s m (%s)", remote.name, stamp, depth, type(exc).__name__)
            continue
        log.debug("job=download variable=%s time=%s depth_m=%s elapsed_s=%.3f",
                  remote.name, stamp, depth, monotonic() - started)
        if not np.isfinite(plane.values).any():
            empty.add(depth)
            continue
        with service.IO_LOCK:
            if count == 0:
                write_day(staging, plane, None, appendable_depth=True)
            else:
                with Dataset(staging, "a") as nc:
                    nc["depth"][count] = depth
                    nc[remote.name][0, count] = plane.isel(time=0, depth=0).transpose("latitude", "longitude").values
        count += 1
        valid.add(depth)
    if not valid and not empty:
        raise OSError("No requested layer could be downloaded")
    return valid, empty


def sync_day(remote, key, remote_id, day, capture, targets, forecast, refresh_hours,
             manual=False, workers=8, reserve_mib=512):
    variable = FIELD_TYPES[key].variable
    times = remote.time.values
    indices = np.flatnonzero(times.astype("datetime64[D]") == np.datetime64(day))
    if len(indices) != 1:
        log.info("Unavailable or ambiguous daily time: %s %s", key, day)
        return "unavailable"
    stamp = times[indices[0]]
    name = service.daily_name(variable, day)
    if forecast:
        path = official_method_dir(key) / name
    else:
        path = service.SOURCE / key / name
    existing = ()
    refresh = False
    if path.is_file():
        existing = present_layers(path, service.source_version(path), variable, stamp, tuple(targets))
        if forecast:
            modified = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            refresh = modified.date() < capture or datetime.now(UTC) - modified >= timedelta(hours=refresh_hours)
    missing = missing_layers(path, targets, existing, manual)
    selected = targets if refresh else missing
    if not selected:
        return "complete" if len(existing) == len(targets) else "deferred"

    with temporary_nc() as staging:
        size = remote.sizes["latitude"] * remote.sizes["longitude"] * max(4, remote.dtype.itemsize)
        require_space(staging.parent, size * len(selected) + (1 << 20), reserve_mib)
        valid, empty = download_layers(staging, remote, stamp, selected, workers)
        if not valid:
            version = service.source_version(path) if path.is_file() else None
            for z in empty:
                _empty_until[path, version, z] = monotonic() + EMPTY_RECHECK_SECONDS
            return "partial" if existing else "empty"
        if refresh and any(service.layer_index(tuple(valid), z) is None for z in existing):
            log.info("Incomplete forecast refresh for %s %s; keeping previous snapshot", key, day)
            return "partial"
        with service.IO_LOCK:
            if forecast:
                now = datetime.now(UTC)
                if day <= now.date():
                    return "deferred"
                with Dataset(staging, "a") as nc:
                    nc.available_at = now.isoformat()
                    nc.source_dataset = remote_id
                publish_days(staging, key, path.parent, issue_day=capture, refresh=refresh, reserve_mib=reserve_mib)
            else:
                folder = service.RAW / key
                folder.mkdir(parents=True, exist_ok=True)
                staging.replace(folder / f"copernicus-{uuid4().hex}.nc")
        if not forecast:
            process_pending(reserve_mib=reserve_mib)

    if not path.is_file():
        return "unpublished"
    version = service.source_version(path)
    published = present_layers(path, version, variable, stamp, tuple(targets))
    for z in empty:
        if service.layer_index(published, z) is None:
            _empty_until[path, version, z] = monotonic() + EMPTY_RECHECK_SECONDS
    gaps = [z for z in targets if service.layer_index(published, z) is None]
    if gaps:
        log.warning("Missing published depths %s %s: %s", key, day, gaps)
        return "partial" if published else "empty"
    return "complete"


def local_status(key, selection, first, last):
    """Return None for a required remote pass, otherwise the count of deferred days."""
    deferred = 0
    previous = _source_checks.get(key)
    if not previous or previous[0] != selection:
        return None
    _, targets, stamps = previous
    variable = FIELD_TYPES[key].variable
    for offset in range((last-first).days + 1):
        day = first + timedelta(days=offset)
        path = service.SOURCE / key / service.daily_name(variable, day)
        if day not in stamps:
            return None
        levels = (present_layers(path, service.source_version(path), variable, stamps[day], targets)
                  if path.is_file() else ())
        if missing_layers(path, targets, levels):
            return None
        if len(levels) != len(targets):
            deferred += 1
    return deferred


def synchronize(config, requested=None, stopping=lambda: False, *, reserve_mib=512,
                model_lookback=None, source_done=None):
    today = datetime.now(UTC).date()
    if requested and requested > today:
        raise ValueError("Manual source synchronization requires today or an earlier UTC date")
    if not config.username or not config.password.get_secret_value():
        raise ValueError("Configure Copernicus credentials before synchronizing")
    import copernicusmarine

    last = requested or (today + WEEK if config.sync_forecasts else today)
    service.RAW.mkdir(parents=True, exist_ok=True)
    with _scan_lock(".copernicus-sync.lock") as acquired:
        if not acquired:
            log.warning("Synchronization already running")
            return 1
        for key, deadline in list(_empty_until.items()):
            if deadline <= monotonic():
                del _empty_until[key]
        if requested is None:
            expire_forecasts(today)
        failures = 0
        for key, remote_id in config.variables.items():
            if stopping():
                return failures + 1
            variable = FIELD_TYPES[key].variable
            lookback = max(config.history_lookback_days, (model_lookback or {}).get(key, 0))
            first = requested or today - timedelta(days=lookback)
            released = False
            try:
                source_only = requested is None and not config.sync_forecasts
                selection = (service.SOURCE, remote_id, first, last, config.model_dump_json(include={"depths_m"}))
                if source_only:
                    pending = local_status(key, selection, first, last)
                    if pending is not None:
                        failures += pending
                        if pending:
                            log.info("Deferring %d empty-layer days for %s", pending, key)
                        continue
                with copernicusmarine.open_dataset(
                    dataset_id=remote_id, variables=[variable], username=config.username,
                    password=config.password.get_secret_value(), start_datetime=first.isoformat(),
                    end_datetime=last.isoformat()+"T23:59:59", **NATIVE_OPTIONS,
                ) as ds:
                    if "depth" not in ds.coords or not ds[variable].attrs.get("units"):
                        raise ValueError("Missing physical depth or variable units")
                    remote = service.validate_field(ds, variable)
                    targets = select_depths(remote.depth.values, config.depths_m)
                    if not targets:
                        failures += 1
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
                    # Finish the source window before spending time on official forecasts.
                    for day in sorted(days, key=lambda d: (d > today, abs(d-today))):
                        if stopping() or datetime.now(UTC).date() != today:
                            return failures + 1
                        if day > today and source_done and not released:
                            source_done(key)
                            released = True
                        try:
                            status = sync_day(remote, key, remote_id, day, today, targets, day > today,
                                              config.forecast_refresh_hours, manual=requested is not None,
                                              workers=config.download_workers, reserve_mib=reserve_mib)
                            if status != "complete":
                                failures += 1
                                log.warning("Sync %s %s: %s", key, day, status)
                        except Exception as exc:
                            failures += 1
                            log.warning("Sync failed for %s %s (%s)", key, day, type(exc).__name__)
            except Exception as exc:
                failures += 1
                log.warning("Cannot read Copernicus dataset %s (%s)", key, type(exc).__name__)
            finally:
                if source_done and not released:
                    source_done(key)
        return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, help="Backfill a single UTC source date")
    logging.basicConfig(level=logging.INFO)
    settings = startup_settings()
    raise SystemExit(1 if synchronize(settings.copernicus, parser.parse_args().date,
                                      reserve_mib=settings.upload.reserve_mib) else 0)
