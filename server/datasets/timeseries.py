"""Read a single native cell across published days and rolling forecast series."""

from datetime import UTC, datetime, timedelta
from math import sqrt
from struct import Struct
import logging

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_catalog import series_for, resolve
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


def eligible_series(dataset_id, base, cutoff, depth):
    """Read one rolling series per provider and method, indexed by valid day."""
    order = tuple(PROVIDERS.values())
    start, end = (base - timedelta(days=7)).isoformat(), (base + timedelta(days=7)).isoformat()
    for entry in sorted(series_for(dataset_id), key=lambda b: order.index(b.identity["provider"])):
        days = {}
        for stamp, item in entry.files.items():
            if not start <= stamp[:10] <= end:
                continue
            available = item.available(stamp, depth)
            if available is None or available > cutoff:
                continue
            if available >= datetime.fromisoformat(stamp):
                continue
            days.setdefault(stamp[:10], []).append(stamp)
        if days:
            yield entry, days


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


def compare_series(entry, depth, x, y, days, now):
    """Compare exact native samples only when the snapshot predates its valid time."""
    # Include the seven preceding days so even the first visible frame has a full lookback.
    start = (days[0] - timedelta(days=7)).isoformat()
    end = days[-1].isoformat()
    rows = []
    for stamp in sorted(entry.files):
        if not start <= stamp[:10] <= end:
            continue
        valid = datetime.fromisoformat(stamp)
        forecast = entry.grid(stamp)
        prediction = _sample(forecast, stamp, depth, x, y)
        reference = error = None
        if valid <= now:
            try:
                source = service.current_grid(forecast.dataset_id, stamp)
            except (KeyError, FileNotFoundError):
                source = None
            if source and source.units and source.units == forecast.units:
                reference = _sample(source, stamp, depth, x, y)
        available = entry.files[stamp].available(stamp, depth)
        on_time = available is not None and available < valid
        if on_time and prediction is not None and reference is not None:
            error = prediction - reference
        rows.append(dict(time=stamp, version=forecast.public_version, units=forecast.units,
                         available_at=available.isoformat() if available else None,
                         prediction=prediction, reference=reference, on_time=on_time, error=error))
    def scores(day):
        since = (day - timedelta(days=7)).isoformat()
        until = day.isoformat()
        pairs = [r for r in rows if since <= r["time"][:10] <= until and r["error"] is not None]
        units = pairs[0]["units"] if pairs else None
        errors = [r["error"] for r in pairs if r["units"] == units]
        n = len(errors)
        return dict(start=since, count=n, units=units,
                    mae=sum(map(abs, errors)) / n if n else None,
                    rmse=sqrt(sum(e * e for e in errors) / n) if n else None)

    daily = {day.isoformat(): scores(day) for day in days}
    return dict(entry.identity, rows=rows, daily=daily, **daily[days[7].isoformat()])


def point_series(dataset_id, base, lon, lat, depth, forecast_id=None, *, versions=None):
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
        sample = _sample(grid, stamp, depth, x, y) if grid.units == units else None
        if versions is not None and sample is not None:
            key = grid.forecast["forecast_id"] if grid.forecast else "source"
            versions.setdefault(key, {})[stamp[:10]] = grid.public_version
        return sample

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
    cutoff = datetime.now(UTC)
    after = [source_value(day) for day in days[8:]]
    archive, series = [], []
    for entry, stamps in eligible_series(dataset_id, base, cutoff, depth):
        for window, lines in ((days[8:], series), (days[:8], archive)):
            selected_times = [daily_stamp(stamps.get(day.isoformat(), ())) for day in window]
            if any(selected_times):
                points = [value(entry.grid(stamp), stamp) if stamp else None for stamp in selected_times]
                lines.append(dict(entry.identity, values=points))
    result = dict(dataset_id=dataset_id, variable=variable, units=units, depth_m=depth, cell=cell,
                  history=dict(dates=days[:7], values=history), baseline=dict(date=base, value=baseline),
                  source_after=dict(dates=days[8:], values=after),
                  forecast_history=dict(dates=days[:8], series=archive),
                  forecast=dict(dates=days[8:], series=series))
    if selected:
        result["comparison"] = compare_series(selected, depth, x, y, days, cutoff)
    return result
