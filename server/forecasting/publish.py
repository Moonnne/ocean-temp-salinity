"""Stage one valid day in bounded memory and send it through the platform publisher."""

from datetime import UTC, datetime
import logging

from netCDF4 import Dataset
import numpy as np
import xarray as xr

from server.datasets import service
from server.datasets.preprocess import preprocessing_lock, publish_days, require_space, write_day
from server.datasets.uploads import staging_file
from server.forecasting.repository import read_band


def _predict_layer(frames, method, depth, lead, idle, *, diagnostics=None):
    # Keep full-width bands so longitude wraps correctly across the antimeridian.
    base = frames[-1]
    grid = base.grid
    height, width = grid.shape
    signature = tuple((f.grid.path, f.grid.version, f.time) for f in frames)
    result = None
    fallback = 0
    for start in range(0, height, service.BLOCK):
        if not idle():
            return None
        end = min(height, start + service.BLOCK)
        rows = slice(max(0, start - method.halo), min(height, end + method.halo))
        center = slice(start - rows.start, end - rows.start)
        initial = None

        def fit():
            nonlocal initial
            history = read_band(frames, depth, rows)
            initial = history.values[-1, center].copy()
            count = method.fallback_count(history, center)
            return method.fit(history)[center].tobytes() + count.to_bytes(8, "little")

        # Only store tendencies in spare capacity. A forecast must not displace map tiles.
        if method.history_days > 1:
            key = ("tendency", method.name, signature, depth, start)
            raw = service.BLOCKS.get(key, fit, spare_only=True)
        else:
            raw = fit()

        if initial is None:
            z = service.layer_index(grid.depths, depth)
            initial = service.read_cells(grid.path, grid.variable, grid.direct, base.time, z,
                                         slice(start, end), slice(None))
        if result is None:
            result = np.empty((height, width), dtype=initial.dtype)
        delta = np.frombuffer(raw, dtype=initial.dtype, count=initial.size).reshape(initial.shape)
        fallback += int.from_bytes(raw[-8:], "little")
        result[start:end] = method.project(initial, delta, lead, grid.variable)
    wet = np.count_nonzero(np.isfinite(result))
    if diagnostics is not None:
        diagnostics.update(wet=int(wet), fallback=fallback, fraction=fallback / max(1, wet))
    logging.getLogger(__name__).info(
        "method=%s run=%s depth=%s lead=%d wet=%d fallback=%d fraction=%.6f",
        method.name, base.stamp, depth, lead, wet, fallback, fallback / max(1, wet))
    return result


def publish(frames, method, valid, depths, target, idle, *, prediction=None, reserve_mib=512):
    """Read one precomputed model layer at a time, compress the daily stack once."""
    base = frames[-1]
    grid = base.grid
    lead = (valid - base.stamp).days
    with service.open_field(grid.path) as ds:
        field = service.validate_field(ds, grid.variable)
        lat, lon, attrs = field.latitude.values, field.longitude.values, field.attrs
    with staging_file() as staging:
        size = grid.shape[0] * grid.shape[1] * grid.itemsize * len(depths)
        require_space(staging.parent, size + (1 << 20), reserve_mib)
        diagnostics = {}
        for index, depth in enumerate(depths):
            detail = dict(inputs=[dict(dataset_id=f.grid.dataset_id, time=f.stamp.isoformat(),
                                       version=f.grid.version, origins=f.grid.origins)
                                  for f in frames if f.has_depth(depth)])
            diagnostics[str(depth)] = detail
            plane = (prediction(depth) if prediction is not None else
                     _predict_layer(frames, method, depth, lead, idle, diagnostics=detail))
            if plane is None or not idle():
                return False
            if not np.isfinite(plane).any():
                raise ValueError("Refusing to publish an empty forecast layer")
            with service.IO_LOCK:
                if index == 0:
                    coords = dict(time=[np.datetime64(valid.replace(tzinfo=None), "s")],
                                  depth=[depth], latitude=lat, longitude=lon)
                    first = xr.DataArray(plane[None, None], coords=coords, dims=tuple(coords),
                                         name=grid.variable, attrs=attrs)
                    write_day(staging, first, None, appendable_depth=True)
                    del first
                else:
                    with Dataset(staging, "a") as nc:
                        nc["depth"][index] = depth
                        nc[grid.variable][0, index] = plane
            del plane

        with preprocessing_lock() as locked:
            if not locked or not idle():
                return False
            for frame in frames:
                frame.check()
            now = datetime.now(UTC)
            if valid.date() <= now.date():
                return False
            with service.IO_LOCK, Dataset(staging, "a") as nc:
                nc.available_at = now.isoformat()
                nc.run_time = base.stamp.isoformat()
                nc.source_dataset = grid.dataset_id
            publish_days(staging, grid.dataset_id, target.parent, issue_day=base.stamp.date(),
                         reserve_mib=reserve_mib, diagnostics=diagnostics)
    return True
