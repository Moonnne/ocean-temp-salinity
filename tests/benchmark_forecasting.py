"""Read-only rolling-origin comparison on native global NC tiles, independent of the worker."""

import argparse
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import median
from time import perf_counter

import h5py
import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.forecasting.algorithms import ALGORITHMS
from server.forecasting.contract import History
from server.forecasting.evaluation import Score


def windows():
    rng = np.random.default_rng(42)
    for y in np.array_split(np.arange(2040), 6):
        for x in np.array_split(np.arange(4320), 4):
            r = rng.integers(y[0], y[-1] - 143)
            c = rng.integers(x[0], x[-1] - 143)
            yield slice(r, r + 144), slice(c, c + 144)


def benchmark(root, key, start, end):
    variable = FIELD_TYPES[key].variable
    tiles = list(windows())
    samples, dates = [], []
    for day in np.arange(np.datetime64(start), np.datetime64(end) + np.timedelta64(1, "D")):
        path = root / key / service.daily_name(variable, day.item())
        if not path.exists():
            continue
        grid = service.prepare(path, service.source_version(path))
        if not grid.direct or len(grid.times) != 1:
            raise ValueError("This benchmark needs standard single-time daily outputs")
        if dates and (depths != grid.depths or units != grid.units or stamp != grid.times[0][10:]):
            raise ValueError("Compare only matching times, depths and units")
        depths, units, stamp = grid.depths, grid.units, grid.times[0][10:]
        dates.append(day)
        with h5py.File(path, "r") as nc:
            samples.append([nc[variable][0, :, y, x] for y, x in tiles])
    if len(dates) < 4:
        raise ValueError(f"Insufficient sample for {key}")
    scores = defaultdict(Score)
    timings = defaultdict(list)
    days = np.array(dates).astype(int)
    for tile, (y, x) in enumerate(tiles):
        data = np.stack([values[tile] for values in samples])
        lat, lon = service.GLOBAL_LAT[y], service.GLOBAL_LON[x]
        weights = np.cos(np.deg2rad(lat[8:-8]))[:, None]
        for i in range(2, len(days) - 1):
            targets = [(j, days[j] - days[i]) for j in range(i + 1, len(days)) if days[j] - days[i] <= 7]
            if not targets:
                continue
            for name, method in ALGORITHMS.items():
                before = perf_counter()
                window = slice(np.searchsorted(days, days[i] - method.history_days + 1), i + 1)
                offsets = days[window] - days[i]
                delta = np.stack([method.fit(History(data[window, z], offsets, lat, lon,
                                                     depth, variable, units, cyclic=False))
                                  for z, depth in enumerate(depths)])
                forecast = [method.project(data[i], delta, lead, variable) for lead in range(1, 8)]
                timings[name].append((perf_counter() - before) * 1000)
                for j, lead in targets:
                    prediction = forecast[lead - 1][:, 8:-8, 8:-8]
                    actual = data[j, :, 8:-8, 8:-8]
                    for group in (0, lead):
                        scores[name, group].add(prediction, actual, weights)
    print(key, dates, depths)
    for name, elapsed in timings.items():
        print(name, "median_ms", round(median(elapsed), 3), scores[name, 0].metrics())
        print("RMSE D+1..7", [scores[name, lead].metrics()["rmse"] for lead in range(1, 8)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=service.SOURCE)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if not 3 <= (args.end - args.start).days <= 30:
        parser.error("Choose a 4 to 31 day evaluation period")
    for dataset in FIELD_TYPES:
        benchmark(args.source, dataset, args.start, args.end)
