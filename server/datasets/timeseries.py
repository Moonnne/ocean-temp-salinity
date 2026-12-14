"""Read a single native cell across published days and independent forecast batches."""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
import logging

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import forecast_batches
from server.datasets.preprocess import is_published_forecast


def cell_at(lon, lat):
    west = service.boundaries(service.GLOBAL_LON)
    south = service.boundaries(service.GLOBAL_LAT).clip(-90, 90)
    lon = (lon-west[0]) % 360 + west[0]
    x = int(np.searchsorted(west, lon, side="right")-1)
    # Same north-inclusive, south-exclusive latitude edges as the map.
    y = int(np.searchsorted(south, lat, side="left")-1)
    if not (0 <= x < len(west)-1 and 0 <= y < len(south)-1):
        raise ValueError("Point outside the native grid")
    return x, y, dict(center=[service.GLOBAL_LON[x], service.GLOBAL_LAT[y]],
                      bbox=[west[x], south[y], west[x+1], south[y+1]], factor=1)


@lru_cache(maxsize=256)
def forecast_info(path, version, variable, day):
    with service.open_field(path) as ds:
        field = service.validate_field(ds, variable)
        if not is_published_forecast(ds, field, day):
            return None
        available = datetime.fromisoformat(ds.attrs["available_at"])
        run = ds.attrs.get("run_time")
        if available.tzinfo is None:
            return None
        if run:
            issued = datetime.fromisoformat(run)
            if issued.tzinfo is None or issued > available:
                return None
        return (field.time.values, field.depth.values, field.attrs.get("units"),
                service.direct_layout(ds, field), available, run)


def day_value(folder, day, variable, x, y, depth, cutoff=None):
    path = folder / service.daily_name(variable, day)
    if not path.is_file():
        return None
    try:
        version = service.source_version(path)
        if cutoff is None:
            grid = service.prepare(path, version)
            times = np.array([np.datetime64(t[:-1]) for t in grid.times])
            levels, units, direct, run = grid.depths, grid.units, grid.direct, None
        else:
            info = forecast_info(path, version, variable, day)
            if info is None:
                return None
            times, levels, units, direct, available, run = info
            if available > cutoff:
                return None
        if len(times) == 1:
            t = 0
        else:
            matches = np.flatnonzero(times == np.datetime64(day))
            if len(matches) != 1:
                return None
            t = int(matches[0])
        layers = np.flatnonzero(np.isclose(levels, depth, atol=1e-4, rtol=0))
        value = None
        if len(layers) == 1:
            sample = float(service.read_cells(path, variable, direct, t, int(layers[0]), y, x))
            if np.isfinite(sample):
                value = sample
        if version != service.source_version(path):
            return None
        return value, units or None, run
    except (service.SourceChanged, OSError, ValueError, KeyError, TypeError, RuntimeError):
        logging.getLogger(__name__).warning("Unavailable point data: %s", path)
        return None


def point_series(dataset_id, base, lon, lat, depth):
    variable = FIELD_TYPES[dataset_id].variable
    x, y, cell = cell_at(lon, lat)
    days = [base + timedelta(days=i) for i in range(-7, 8)]
    source = service.SOURCE / dataset_id
    units = None

    def values(folder, dates, cutoff=None):
        nonlocal units
        result = []
        runs = set()
        for day in dates:
            record = day_value(folder, day, variable, x, y, depth, cutoff)
            if record is None:
                result.append(None)
                continue
            value, unit, run = record
            runs.add(run)
            if unit and units is None:
                units = unit
            result.append(value if unit and unit == units else None)
        return result, runs

    baseline, _ = values(source, [base])
    history, _ = values(source, days[:7])
    cutoff = min(datetime.now(UTC), datetime.combine(base, datetime.max.time(), UTC))
    series = []
    for provider, method, batches in forecast_batches(dataset_id, base, cutoff):
        for batch, folder in batches:
            eligible = [day for day in days[8:] if day <= batch + timedelta(days=7)]
            points, runs = values(folder, eligible, cutoff)
            if len(runs) != 1:
                continue
            # Keep the newest published batch even for a masked or missing layer.
            series.append(dict(provider=provider, method=method, batch_date=batch.isoformat(),
                               run_time=runs.pop(), values=points + [None] * (7 - len(points))))
            break
    return dict(dataset_id=dataset_id, variable=variable, units=units, depth_m=depth, cell=cell,
                history=dict(dates=days[:7], values=history), baseline=dict(date=base, value=baseline[0]),
                forecast=dict(dates=days[8:], series=series))
