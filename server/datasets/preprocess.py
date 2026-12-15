"""Validate global inputs and publish daily files, merging one depth plane at a time."""

from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
import errno
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic

from netCDF4 import Dataset
import numpy as np
import xarray as xr

from server.datasets import service, uploads
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import generated_inputs


log = logging.getLogger(__name__)
_seen_inputs = {}


def validate_upload(path, dataset_id):
    with service.IO_LOCK, xr.open_dataset(path, engine="netcdf4", cache=False) as ds:
        validate_source_days(service.validate_field(ds, FIELD_TYPES[dataset_id].variable))


def validate_source_days(field):
    if field.time.values.max().astype("datetime64[D]").item() > datetime.now(UTC).date():
        raise ValueError("Future dates require a forecast batch")


def layer_publications(attrs, nt, nz):
    """Read UTC publication times aligned with the daily (time, depth) axes."""
    default = attrs["available_at"]
    if "layer_available_at" not in attrs:
        return [[default] * nz for _ in range(nt)]
    matrix = json.loads(attrs["layer_available_at"])
    if len(matrix) != nt or any(len(row) != nz for row in matrix):
        raise ValueError("Invalid layer publication timestamps")
    return matrix


def align_depths(new, old):
    levels = []
    for depth in new.depth.values:
        index = service.layer_index(old.depth.values, depth)
        levels.append(float(depth if index is None else old.depth.values[index]))
    if len(set(levels)) != len(levels):
        raise ValueError("Ambiguous depth supplement")
    return new.assign_coords(depth=levels)


def write_day(path, new, old, *, appendable_depth=False, refresh=False, attrs=None, previous=None):
    """Return whether publication would add any data; reject conflicting full planes."""
    if old is not None:
        new = align_depths(new, old)
    fields = [new] if old is None else [old, new]
    if old is not None and old.attrs.get("units") != new.attrs.get("units"):
        raise ValueError("Existing and incoming variable units differ")
    times = np.unique(np.concatenate([f.time.values for f in fields]))
    depths = np.unique(np.concatenate([f.depth.values for f in fields]))
    changed = refresh or old is None or len(times) != old.sizes["time"] or len(depths) != old.sizes["depth"]
    with Dataset(path, "w") as nc:
        for key, values, units in (
            ("time", times.astype("datetime64[s]").astype("int64"), "seconds since 1970-01-01"),
            ("depth", depths, "m"), ("latitude", fields[0].latitude.values, "degrees_north"),
            ("longitude", fields[0].longitude.values, "degrees_east"),
        ):
            nc.createDimension(key, None if key == "depth" and appendable_depth else len(values))
            native_dtype = values.dtype.newbyteorder("=")
            coord = nc.createVariable(key, native_dtype, (key,))
            coord.units = units
            coord[:] = values.astype(native_dtype, copy=False)
        dtype = np.result_type(np.float32, *(f.dtype for f in fields))
        # The appendable download spool is temporary. Compress once, at publication.
        encoding = {} if appendable_depth else dict(
            zlib=True, shuffle=True, complevel=1,
            chunksizes=(1, 1, min(256, new.sizes["latitude"]), min(256, new.sizes["longitude"])))
        var = nc.createVariable(new.name, dtype, ("time", "depth", "latitude", "longitude"),
                                fill_value=np.nan, **encoding)
        for key in ("units", "standard_name", "long_name", "cell_methods", "unit_long"):
            if key in new.attrs:
                var.setncattr(key, new.attrs[key])
        published = [[None] * len(depths) for _ in times] if attrs else None
        for i, time in enumerate(times):
            for j, depth in enumerate(depths):
                plane = None
                for f in fields:
                    if time not in f.time.values or depth not in f.depth.values:
                        continue
                    data = f.sel(time=time, depth=depth).transpose("latitude", "longitude").values
                    if plane is not None:
                        if not np.isfinite(data).any() or np.array_equal(plane, data, equal_nan=True):
                            continue
                        if not refresh and np.isfinite(plane).any():
                            raise ValueError(f"Conflicting values at {time}, depth {depth}")
                        changed = True
                    plane = data
                    if attrs:
                        if f is old:
                            t = old.get_index("time").get_loc(time)
                            z = old.get_index("depth").get_loc(depth)
                            published[i][j] = previous[t][z]
                        else:
                            published[i][j] = attrs["available_at"]
                if plane is not None:
                    var[i, j] = plane
        if attrs:
            nc.setncatts(attrs)
            nc.ots_layout = "forecast-v1"
            nc.layer_available_at = json.dumps(published)
            nc.available_at = min(stamp for row in published for stamp in row if stamp)
    return changed


def preprocess(path: Path, dataset_id: str):
    return publish_days(path, dataset_id, service.SOURCE / dataset_id)


def is_published_forecast(ds, field, day):
    """A producer may deposit an unfinished-format NC under the final daily name."""
    original = ds[field.name]
    encoding = original.encoding
    return (
        "available_at" in ds.attrs and set(ds.data_vars) == {field.name}
        and original.dims == ("time", "depth", "latitude", "longitude")
        and encoding.get("zlib") and encoding.get("shuffle") and encoding.get("complevel") == 1
        and tuple(encoding.get("chunksizes") or ()) == (
            1, 1, min(256, field.sizes["latitude"]), min(256, field.sizes["longitude"]))
        and np.all(field.time.values.astype("datetime64[D]") == np.datetime64(day))
        and all(np.array_equal(original[k].values, field[k].values) for k in ("longitude", "latitude"))
        and np.all(np.diff(field.depth.values) > 0)
    )


def forecast_attrs(metadata):
    attrs = {key: metadata[key] for key in ("available_at", "run_time", "source_dataset") if key in metadata}
    attrs.setdefault("available_at", datetime.now(UTC).isoformat())
    for key in ("available_at", "run_time"):
        if key in attrs:
            stamp = datetime.fromisoformat(attrs[key])
            if stamp.utcoffset() is None:
                raise ValueError(f"Expected timezone on {key}")
            attrs[key] = stamp.astimezone(UTC).isoformat()
    if "run_time" in attrs and datetime.fromisoformat(attrs["run_time"]) > datetime.fromisoformat(attrs["available_at"]):
        raise ValueError("run_time is later than available_at")
    return attrs


def publish_days(path, dataset_id, folder, *, batch=None, refresh=False):
    """Stage all UTC days before publishing. Forecasts are scoped to a single batch."""
    variable = FIELD_TYPES[dataset_id].variable
    folder.mkdir(parents=True, exist_ok=True)
    staged = []
    targets = []
    # Close every NC handle before replacing its file (also required on Windows).
    with service.IO_LOCK, ExitStack() as cleanup:
        with xr.open_dataset(path, engine="netcdf4", cache=False) as ds:
            field = service.validate_field(ds, variable)
            days = field.time.values.astype("datetime64[D]")
            if batch is None:
                validate_source_days(field)
            attrs = forecast_attrs(ds.attrs) if batch is not None else {}
            if batch is not None and (days.min().item() <= batch or days.max().item() > batch + timedelta(days=7)):
                raise ValueError("Forecast valid dates must be within batch day +1 through +7")
            for day in np.unique(days):
                target = folder / service.daily_name(variable, day.item())
                targets.append(target)
                if batch is not None and target == path and is_published_forecast(ds, field, day):
                    continue
                with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as tmp:
                    staging = Path(tmp.name)
                cleanup.callback(staging.unlink, missing_ok=True)
                with ExitStack() as opened:
                    old = None
                    prior_layers = None
                    normalize_existing = False
                    if target.is_file() and target != path:
                        existing = opened.enter_context(xr.open_dataset(target, engine="netcdf4"))
                        old = service.validate_field(existing, variable)
                        if not np.all(old.time.values.astype("datetime64[D]") == day):
                            raise ValueError(f"Published date mismatch: {target.name}")
                        if batch is not None:
                            normalize_existing = not is_published_forecast(existing, old, day)
                            previous = forecast_attrs(existing.attrs)
                            if previous.get("run_time") != attrs.get("run_time"):
                                raise ValueError("Cannot merge different forecast runs")
                            prior_layers = layer_publications({**existing.attrs, **previous},
                                                              old.sizes["time"], old.sizes["depth"])
                    daily = field.isel(time=np.flatnonzero(days == day))
                    if write_day(staging, daily, old, refresh=refresh, attrs=attrs,
                                 previous=prior_layers) or normalize_existing:
                        staged.append((staging, target))
        # If the multi-day input already has a final daily name, consume it last.
        for staging, target in sorted(staged, key=lambda pair: pair[1] == path):
            with service.PUBLISH_LOCK:
                staging.replace(target)
            if batch is None:
                service.catalog.cache_clear()
            else:
                service.forecast_revision += 1
    return targets


@contextmanager
def _scan_lock(filename=".preprocess.lock"):
    """Serialize daily-file merges across the server and local CLI on this machine."""
    with (service.RAW / filename).open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            yield False
        else:
            yield True
        # Closing the handle also releases the OS lock after a failed run.


def preprocessing_lock():
    """Share the publication lock with internal writers and the local CLI."""
    service.RAW.mkdir(parents=True, exist_ok=True)
    return _scan_lock()


def _pending_inputs():
    for dataset in FIELD_TYPES:
        for path in sorted((service.RAW / dataset).iterdir()):
            if not path.is_symlink() and path.is_file():
                yield dataset, path, None
    yield from generated_inputs()


def _signature(path):
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def process_pending(one=False):
    """Consume complete inputs after publication; leave conflicting inputs for inspection."""
    for dataset_id in FIELD_TYPES:
        (service.RAW / dataset_id).mkdir(parents=True, exist_ok=True)
    with preprocessing_lock() as acquired:
        if not acquired:
            return
        unseen = set(_seen_inputs)
        for dataset_id, path, batch in _pending_inputs():
            unseen.discard(path)
            try:
                signature = _signature(path)
            except OSError:
                continue
            start = monotonic()
            try:
                if _seen_inputs.get(path) == signature:
                    continue
                if batch is None:
                    uploads.update(path, "processing")
                    targets = preprocess(path, dataset_id)
                else:
                    targets = publish_days(path, dataset_id, path.parent, batch=batch)
                if path not in targets and _signature(path) == signature:
                    path.unlink()
                    uploads.update(path, "published")
                _seen_inputs.pop(path, None)
                if path not in targets:
                    log.info("job=publish dataset=%s batch=%s days=%d elapsed_s=%.3f",
                             dataset_id, batch, len(targets), monotonic() - start)
                if batch is not None:
                    for target in targets:
                        unseen.discard(target)
                        _seen_inputs[target] = _signature(target)
            except FileNotFoundError:
                uploads.update(path, "failed", "Input or destination unavailable")
                continue
            except (KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
                if isinstance(exc, OSError) and exc.errno and exc.errno > 0:
                    uploads.update(path, "queued")
                    log.warning("job=publish dataset=%s retry_errno=%s", dataset_id, exc.errno)
                    continue
                reason = "Conflicting data" if "Conflicting" in str(exc) else "Invalid or incompatible NetCDF"
                log.warning("job=publish dataset=%s input=%r rejected=%s detail=%s", dataset_id,
                            path.name, reason, str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
                uploads.update(path, "failed", reason)
                _seen_inputs[path] = signature
            if one:
                return
        for previous in unseen:
            _seen_inputs.pop(previous, None)
