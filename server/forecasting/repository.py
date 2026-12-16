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


def frame_on(key: str, day: date):
    path = service.SOURCE / key / service.daily_name(FIELD_TYPES[key].variable, day)
    if not path.is_file():
        return None
    grid = service.prepare(path, service.source_version(path))
    stamp = daily_stamp(grid.times)
    if not stamp or not grid.units:
        return None
    return Frame(grid, grid.times.index(stamp), datetime.fromisoformat(stamp))


def latest(key, horizon, now):
    for age in range(horizon):
        frame = frame_on(key, now.date() - timedelta(days=age))
        if frame and frame.stamp <= now:
            return frame
    return None


def history_for(base, window):
    frames = []
    for days in range(window - 1, 0, -1):
        when = base.stamp - timedelta(days=days)
        prior = frame_on(base.grid.dataset_id, when.date())
        if prior and prior.stamp == when and prior.grid.units == base.grid.units:
            frames.append(prior)
    return [*frames, base]


def read_band(frames, depth, rows):
    arrays, offsets = [], []
    base = frames[-1]
    for frame in frames:
        grid = frame.grid
        level = service.layer_index(grid.depths, depth)
        if level is None:
            continue
        data = service.read_cells(grid.path, grid.variable, grid.direct, frame.time, level, rows, slice(None))
        arrays.append(data)
        offsets.append((frame.stamp - base.stamp).days)
    return History(np.stack(arrays, dtype=arrays[-1].dtype), np.asarray(offsets), service.GLOBAL_LAT[rows],
                   service.GLOBAL_LON, depth, base.grid.variable, base.grid.units)


def destination(base, method, valid, provider="algorithm"):
    grid = base.grid
    path = (service.DATA / "forecasts" / provider / grid.dataset_id / method
            / base.stamp.date().isoformat() / service.daily_name(grid.variable, valid.date()))
    if path.resolve() != path.absolute():
        raise ValueError("Forecast outputs must stay inside the local batch directory")
    return path


@lru_cache(maxsize=256)
def _existing(path, version, variable, day):
    return forecast_info(path, version, variable, day)


def missing_depths(path, base, valid):
    if not path.exists():
        return base.grid.depths
    previous = _existing(path, service.source_version(path), base.grid.variable, valid.date())
    stamp = valid.strftime("%Y-%m-%dT%H:%M:%SZ")
    if (not previous or not previous.run or datetime.fromisoformat(previous.run) != base.stamp
            or stamp not in previous.layers):
        raise ValueError("Existing output has a different forecast run or format")
    return [z for z in base.grid.depths if previous.available(stamp, z) is None]
