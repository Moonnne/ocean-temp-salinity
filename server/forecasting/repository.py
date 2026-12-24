"""Read published daily source grids and inspect generated forecasts."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_catalog import forecast_info
from server.datasets.timeseries import daily_stamp
from server.forecasting.contract import History


@dataclass(frozen=True)
class Frame:
    grid: service.Grid
    time: int
    stamp: datetime

    def check(self):
        if service.source_version(self.grid.path) != self.grid.version:
            raise service.SourceChanged

    def has_depth(self, depth):
        grid = self.grid
        level = service.layer_index(grid.depths, depth)
        return level is not None and service.wet_layer(
            grid.path, grid.version, grid.variable, grid.direct, self.time, level, grid.shape[0])


def frame_on(key: str, day: date, *, root=None, allowed=None):
    path = (root or service.SOURCE) / key / service.daily_name(FIELD_TYPES[key].variable, day)
    if not path.is_file():
        return None
    grid = service.prepare(path, service.source_version(path))
    stamp = daily_stamp(grid.times)
    if not stamp or not grid.units or (allowed is not None and not set(grid.origins) <= set(allowed)):
        return None
    return Frame(grid, grid.times.index(stamp), datetime.fromisoformat(stamp))


def latest(key, horizon, now, allowed=None):
    for age in range(horizon):
        frame = frame_on(key, now.date() - timedelta(days=age), allowed=allowed)
        if frame and frame.stamp <= now and any(frame.has_depth(z) for z in frame.grid.depths):
            return frame
    return None


def history_for(base, window, allowed=None):
    frames = []
    for days in range(window - 1, 0, -1):
        when = base.stamp - timedelta(days=days)
        prior = frame_on(base.grid.dataset_id, when.date(), root=base.grid.path.parent.parent, allowed=allowed)
        if prior and prior.stamp == when and prior.grid.units == base.grid.units:
            frames.append(prior)
    return [*frames, base]


def read_band(frames, depth, rows):
    arrays, offsets = [], []
    base = frames[-1]
    for frame in frames:
        grid = frame.grid
        level = service.layer_index(grid.depths, depth)
        if level is None or not frame.has_depth(depth):
            continue
        data = service.read_cells(grid.path, grid.variable, grid.direct, frame.time, level, rows, slice(None))
        arrays.append(data)
        offsets.append((frame.stamp - base.stamp).days)
    return History(np.stack(arrays, dtype=arrays[-1].dtype), np.asarray(offsets), service.GLOBAL_LAT[rows],
                   service.GLOBAL_LON, depth, base.grid.variable, base.grid.units)


def destination(base, method, valid, provider="algorithm"):
    grid = base.grid
    path = (service.DATA / "forecasts" / provider / grid.dataset_id / method
            / service.daily_name(grid.variable, valid.date()))
    if path.resolve() != path.absolute():
        raise ValueError("Forecast outputs must stay inside the local method directory")
    return path


@lru_cache(maxsize=256)
def _existing(path, version, key, day):
    previous = forecast_info(path, version, FIELD_TYPES[key].variable, day)
    return previous, service.prepare(path, version, key) if previous else None


def missing_depths(path, base, valid):
    depths = [z for z in base.grid.depths if base.has_depth(z)]
    if not path.exists():
        return depths
    version = service.source_version(path)
    previous, grid = _existing(path, version, base.grid.dataset_id, valid.date())
    stamp = valid.strftime("%Y-%m-%dT%H:%M:%SZ")
    if not previous or not previous.run:
        raise ValueError("Invalid forecast metadata")
    issued = datetime.fromisoformat(previous.run)
    if issued > base.stamp:
        return []
    if issued < base.stamp:
        return depths
    if stamp not in previous.layers:
        raise ValueError("Invalid forecast time")
    time = grid.times.index(stamp)
    return [z for z in depths if previous.available(stamp, z) is None
            or not service.wet_layer(path, version, base.grid.variable, grid.direct, time,
                                     service.layer_index(grid.depths, z), grid.shape[0])]
