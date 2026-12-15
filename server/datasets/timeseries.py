"""Read a single native cell across published days and independent forecast batches."""

from datetime import UTC, datetime, timedelta
from math import sqrt
from struct import Struct
import logging

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_catalog import batches_for, resolve
from server.datasets.forecast_storage import PROVIDERS


def cell_at(lon, lat):
    west, south = service.grid_edges()
    # Wrap only at the seam: modulo can move an exact interior edge by one ULP.
    if lon < west[0]:
        lon += 360
    elif lon >= west[-1]:
        lon -= 360
    x = int(np.searchsorted(west, lon, side="right")-1)
    # Same north-inclusive, south-exclusive latitude edges as the map.
    y = int(np.searchsorted(south, lat, side="left")-1)
    if not (0 <= x < len(west)-1 and 0 <= y < len(south)-1):
        raise ValueError("Point outside the native grid")
    return x, y, dict(center=[service.GLOBAL_LON[x], service.GLOBAL_LAT[y]],
                      bbox=[west[x], south[y], west[x+1], south[y+1]], factor=1)


def daily_stamp(stamps):
    if len(stamps) == 1:
        return next(iter(stamps))
    return next((t for t in stamps if t.endswith("T00:00:00Z")), None)


def eligible_batches(dataset_id, base, cutoff, depth):
    """One latest visible run per method. Never backfill its gaps from older runs."""
    seen = set()
    order = tuple(PROVIDERS.values())
    start, end = base.isoformat(), (base + timedelta(days=7)).isoformat()
    for batch in sorted(batches_for(dataset_id), key=lambda b: order.index(b.identity["provider"])):
        info = batch.identity
        key = info["provider"], info["method"]
        if key in seen or info["batch_date"] > cutoff.date().isoformat():
            continue
        days = {}
        for stamp, item in batch.files.items():
            if not start < stamp[:10] <= end:
                continue
            available = item.available(stamp, depth)
            if available is not None and available <= cutoff:
                days.setdefault(stamp[:10], []).append(stamp)
        if days:
            seen.add(key)
            yield batch, days


SAMPLE = Struct("<d")


def _sample(grid, stamp, depth, x, y):
    z = service.layer_index(grid.depths, depth)
    if z is None:
        return None
    t = grid.times.index(stamp)

    def read():
        return SAMPLE.pack(float(service.read_cells(grid.path, grid.variable, grid.direct, t, z, y, x)))

    # Overlapping windows reuse native values without rounding them to the map's Float32.
    key = (grid.path, grid.version, t, z, "point", y, x)
    value, = SAMPLE.unpack(service.BLOCKS.get(key, read))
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
        available = batch.files[stamp].available(stamp, depth)
        on_time = available is not None and available < valid
        if on_time and prediction is not None and reference is not None:
            units = units or forecast.units
            if forecast.units == units:
                error = prediction - reference
                errors.append(error)
        rows.append(dict(time=stamp, version=forecast.public_version, units=forecast.units,
                         available_at=available.isoformat() if available else None,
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

    def value(grid, stamp):
        nonlocal units
        if not stamp or not grid.units:
            return None
        units = units or grid.units
        return _sample(grid, stamp, depth, x, y) if grid.units == units else None

    def source_value(day):
        path = source / service.daily_name(variable, day)
        try:
            grid = service.prepare(path, service.source_version(path))
            return value(grid, daily_stamp(grid.times))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            logging.getLogger(__name__).warning("Unavailable point data: %s", path.name)
            return None

    baseline = source_value(base)
    history = [source_value(day) for day in days[:7]]
    cutoff = min(datetime.now(UTC), datetime.combine(base, datetime.max.time(), UTC))
    series = []
    for batch, stamps in eligible_batches(dataset_id, base, cutoff, depth):
        points = []
        for day in days[8:]:
            stamp = daily_stamp(stamps.get(day.isoformat(), ()))
            points.append(value(batch.grid(stamp), stamp) if stamp else None)
        info = batch.identity
        series.append(dict(provider=info["provider"], method=info["method"], batch_date=info["batch_date"],
                           run_time=info["run_time"], forecast_id=info["forecast_id"], values=points))
    result = dict(dataset_id=dataset_id, variable=variable, units=units, depth_m=depth, cell=cell,
                  history=dict(dates=days[:7], values=history), baseline=dict(date=base, value=baseline),
                  forecast=dict(dates=days[8:], series=series))
    if selected:
        result["comparison"] = compare_batch(selected, depth, x, y)
    return result
