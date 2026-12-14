"""Validate global inputs and publish daily files, merging one depth plane at a time."""

from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
import errno
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from netCDF4 import Dataset
import numpy as np
import xarray as xr

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import generated_inputs


log = logging.getLogger(__name__)
_seen_inputs = {}


def validate_upload(path, dataset_id):
    with service.IO_LOCK, xr.open_dataset(path, engine="netcdf4", cache=False) as ds:
        service.validate_field(ds, FIELD_TYPES[dataset_id].variable)


def write_day(path, new, old, *, appendable_depth=False):
    """Return whether publication would add any data; reject conflicting full planes."""
    fields = [new] if old is None else [old, new]
    if old is not None and old.attrs.get("units") != new.attrs.get("units"):
        raise ValueError("Existing and incoming variable units differ")
    times = np.unique(np.concatenate([f.time.values for f in fields]))
    depths = np.unique(np.concatenate([f.depth.values for f in fields]))
    changed = old is None or len(times) != old.sizes["time"] or len(depths) != old.sizes["depth"]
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
        for i, time in enumerate(times):
            for j, depth in enumerate(depths):
                plane = None
                for f in fields:
                    if time not in f.time.values or depth not in f.depth.values:
                        continue
                    data = f.sel(time=time, depth=depth).transpose("latitude", "longitude").values
                    if plane is None:
                        plane = data
                    elif np.isnan(plane).all():
                        changed |= not np.isnan(data).all()
                        plane = data
                    elif not np.isnan(data).all() and not np.array_equal(plane, data, equal_nan=True):
                        raise ValueError(f"Conflicting values at {time}, depth {depth}")
                if plane is not None:
                    var[i, j] = plane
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


def _forecast_attrs(ds):
    attrs = {key: ds.attrs[key] for key in ("available_at", "run_time", "source_dataset") if key in ds.attrs}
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
            attrs = _forecast_attrs(ds) if batch is not None else {}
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
                    day_attrs = dict(attrs)
                    normalize_existing = False
                    if target.is_file() and target != path and not refresh:
                        existing = opened.enter_context(xr.open_dataset(target, engine="netcdf4"))
                        old = service.validate_field(existing, variable)
                        if not np.all(old.time.values.astype("datetime64[D]") == day):
                            raise ValueError(f"Published date mismatch: {target.name}")
                        if batch is not None:
                            normalize_existing = not is_published_forecast(existing, old, day)
                            previous = _forecast_attrs(existing)
                            if previous.get("run_time") != attrs.get("run_time"):
                                raise ValueError("Cannot merge different forecast runs")
                            day_attrs["available_at"] = max(
                                datetime.fromisoformat(meta["available_at"]) for meta in (previous, attrs)).isoformat()
                    if write_day(staging, field.isel(time=np.flatnonzero(days == day)), old) or normalize_existing:
                        if day_attrs:
                            with Dataset(staging, "a") as nc:
                                nc.setncatts(day_attrs)
                        staged.append((staging, target))
        # If the multi-day input already has a final daily name, consume it last.
        for staging, target in sorted(staged, key=lambda pair: pair[1] == path):
            with service.PUBLISH_LOCK:
                staging.replace(target)
            if batch is None:
                service.catalog.cache_clear()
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
    with _scan_lock() as acquired:
        if not acquired:
            return
        for dataset_id, path, batch in _pending_inputs():
            try:
                signature = _signature(path)
                if _seen_inputs.get(path) == signature:
                    continue
                if batch is None:
                    targets = preprocess(path, dataset_id)
                else:
                    targets = publish_days(path, dataset_id, path.parent, batch=batch)
                if path not in targets and _signature(path) == signature:
                    path.unlink()
                _seen_inputs.pop(path, None)
                if batch is not None:
                    for target in targets:
                        _seen_inputs[target] = _signature(target)
            except FileNotFoundError:
                continue
            except (KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
                if isinstance(exc, OSError) and exc.errno and exc.errno > 0:
                    log.warning("Cannot process %s, will retry: %s", path, exc)
                    continue
                log.warning("Rejected %s: %s", path, exc)
                _seen_inputs[path] = signature
            if one:
                return
