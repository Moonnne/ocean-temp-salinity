"""Read a single native cell across published days and independent forecast batches."""

from datetime import UTC, datetime, timedelta
from math import sqrt
import logging

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import forecast_batches
from server.datasets.forecast_catalog import WEEK, forecast_info, resolve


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


def day_value(folder, day, variable, x, y, depth, cutoff=None):
    path = folder / service.daily_name(variable, day)
    if cutoff is not None:
        today = datetime.now(UTC).date()
        if not today - WEEK <= day <= today + WEEK or path.resolve() != path.absolute():
            return None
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


def _sample(grid, stamp, depth, x, y):
    levels = np.flatnonzero(np.isclose(grid.depths, depth, atol=1e-4, rtol=0))
    if len(levels) != 1:
        return None
    value = float(service.read_cells(grid.path, grid.variable, grid.direct,
                                     grid.times.index(stamp), int(levels[0]), y, x))
    if service.source_version(grid.path) != grid.version:
        raise service.SourceChanged
    return value if np.isfinite(value) else None


def compare_batch(batch, depth, x, y):
    """Compare exact native samples only when the snapshot predates its valid time."""
    now = datetime.now(UTC)
    rows, errors = [], []
    units = None
    for stamp in sorted(batch.files):
        valid = datetime.fromisoformat(stamp)
        forecast = batch.grid(stamp)
        prediction = _sample(forecast, stamp, depth, x, y)
        reference = error = None
        if valid <= now:
            try:
                source = service.current_grid(forecast.dataset_id, stamp)
            except (KeyError, FileNotFoundError):
                source = None
            if source and source.units and source.units == forecast.units:
                reference = _sample(source, stamp, depth, x, y)
        on_time = batch.files[stamp][2] < valid
        if on_time and prediction is not None and reference is not None:
            units = units or forecast.units
            if forecast.units == units:
                error = prediction - reference
                errors.append(error)
        rows.append(dict(time=stamp, version=forecast.public_version, units=forecast.units,
                         prediction=prediction, reference=reference, on_time=on_time, error=error))
    n = len(errors)
    return dict(batch.identity, rows=rows, units=units, count=n,
                mae=sum(map(abs, errors)) / n if n else None,
                rmse=sqrt(sum(e * e for e in errors) / n) if n else None)


def point_series(dataset_id, base, lon, lat, depth, forecast_id=None):
    selected = resolve(dataset_id, forecast_id) if forecast_id is not None else None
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
    result = dict(dataset_id=dataset_id, variable=variable, units=units, depth_m=depth, cell=cell,
                  history=dict(dates=days[:7], values=history), baseline=dict(date=base, value=baseline[0]),
                  forecast=dict(dates=days[8:], series=series))
    if selected:
        result["comparison"] = compare_batch(selected, depth, x, y)
    return result
