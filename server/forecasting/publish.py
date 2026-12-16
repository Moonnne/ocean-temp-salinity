"""Stage one valid day in bounded memory and send it through the platform publisher."""

from datetime import UTC, datetime

from netCDF4 import Dataset
import numpy as np
import xarray as xr

from server.datasets import service
from server.datasets.preprocess import preprocessing_lock, publish_days, write_day
from server.datasets.uploads import staging_file
from server.forecasting.repository import read_band


def _predict_layer(frames, method, depth, lead, idle):
    # Keep full-width bands so longitude wraps correctly across the antimeridian.
    base = frames[-1]
    grid = base.grid
    height, width = grid.shape
    signature = tuple((f.grid.path, f.grid.version, f.time) for f in frames)
    result = None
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
            return method.fit(history)[center].tobytes()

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
        delta = np.frombuffer(raw, dtype=initial.dtype).reshape(initial.shape)
        result[start:end] = method.project(initial, delta, lead)
    return result


def publish(frames, method, valid, depths, target, idle, *, prediction=None):
    """Publish algorithm layers or one precomputed model plane through the same daily writer."""
    if prediction is not None and len(depths) != 1:
        raise ValueError("Expected one model layer")
    base = frames[-1]
    grid = base.grid
    lead = (valid - base.stamp).days
    with service.open_field(grid.path) as ds:
        field = service.validate_field(ds, grid.variable)
        lat, lon, attrs = field.latitude.values, field.longitude.values, field.attrs
    with staging_file() as staging:
        for index, depth in enumerate(depths):
            plane = prediction if prediction is not None else _predict_layer(frames, method, depth, lead, idle)
            if plane is None or not idle():
                return False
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
            publish_days(staging, grid.dataset_id, target.parent, batch=base.stamp.date())
    return True
