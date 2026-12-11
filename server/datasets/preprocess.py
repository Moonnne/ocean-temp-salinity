"""Validate global inputs and publish daily files, merging one depth plane at a time."""

from contextlib import ExitStack, contextmanager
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
            values = values.astype(values.dtype.newbyteorder("="), copy=False)
            coord = nc.createVariable(key, values.dtype, (key,))
            coord.units = units
            coord[:] = values
        dtype = np.result_type(np.float32, *(f.dtype for f in fields))
        var = nc.createVariable(new.name, dtype, ("time", "depth", "latitude", "longitude"),
                                fill_value=np.nan)
        for key in ("units", "standard_name", "long_name"):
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
    variable = FIELD_TYPES[dataset_id].variable
    folder = service.SOURCE / dataset_id
    folder.mkdir(parents=True, exist_ok=True)
    staged = []
    targets = []
    # Close every NC handle before replacing its file (also required on Windows).
    with service.IO_LOCK, ExitStack() as cleanup:
        with xr.open_dataset(path, engine="netcdf4", cache=False) as ds:
            field = service.validate_field(ds, variable)
            days = field.time.values.astype("datetime64[D]")
            for day in np.unique(days):
                suffix = str(day).replace("-", "_")
                matches = list(folder.glob(f"*_{suffix}.nc"))
                if len(matches) > 1:
                    raise ValueError(f"Duplicate published day: {day}")
                target = (matches[0] if matches else
                          folder / f"cmems_mod_glo_phy-{variable}_anfc_0.083deg_P1D-m_{suffix}.nc")
                targets.append(target)
                with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as tmp:
                    staging = Path(tmp.name)
                cleanup.callback(staging.unlink, missing_ok=True)
                with ExitStack() as opened:
                    old = None
                    if matches:
                        existing = opened.enter_context(xr.open_dataset(target, engine="netcdf4"))
                        old = service.validate_field(existing, variable)
                        if not np.all(old.time.values.astype("datetime64[D]") == day):
                            raise ValueError(f"Published date mismatch: {target.name}")
                    if write_day(staging, field.isel(time=np.flatnonzero(days == day)), old):
                        staged.append((staging, target))
        for staging, target in staged:
            staging.replace(target)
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


def process_pending(one=False):
    """Consume regular raw files only after every daily slice has been published."""
    for dataset_id in FIELD_TYPES:
        (service.RAW / dataset_id).mkdir(parents=True, exist_ok=True)
    with _scan_lock() as acquired:
        if not acquired:
            return
        for dataset_id in FIELD_TYPES:
            for path in sorted((service.RAW / dataset_id).iterdir()):
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    stat = path.stat()
                    signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
                    if _seen_inputs.get(path) == signature:
                        continue
                    preprocess(path, dataset_id)
                    current = path.stat()
                    if (current.st_ino, current.st_size, current.st_mtime_ns) == signature:
                        path.unlink()
                    _seen_inputs.pop(path, None)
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
