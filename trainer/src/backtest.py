"""Rolling-origin evaluation of the deployed model and default algorithms on held-out days."""
import argparse
from collections import defaultdict
from datetime import date, timedelta
import json
from time import perf_counter

import numpy as np

from server.datasets import service
from server.datasets.cache import BlockCache
from server.forecasting.algorithms import ALGORITHMS
from server.forecasting.evaluation import Score
from server.forecasting.models import MODELS
from server.forecasting.publish import _predict_layer
from server.forecasting.repository import frame_on, history_for
from .samples import check_versions, split_dates, verify_data
from .settings import CONFIG, SOURCE, SPLITS, WORK

METHODS = {"global-temperature": "damped_trend", "global-salinity": "recent_change"}


def region_masks(bounds):
    lat, lon = service.GLOBAL_LAT, service.GLOBAL_LON
    if not bounds:
        return slice(None), slice(None)
    west, south, east, north = bounds
    if not (-90 <= south < north <= 90 and -180 <= west <= 180 and -180 <= east <= 180):
        raise ValueError("Expected west south east north in degrees")
    x = (lon >= west) & (lon <= east) if west <= east else (lon >= west) | (lon <= east)
    y = (lat >= south) & (lat <= north)
    if not x.any() or not y.any():
        raise ValueError("No cells inside region")
    return np.ix_(y, x)


def read(frame, depth):
    grid = frame.grid
    z = service.layer_index(grid.depths, depth)
    return service.read_cells(grid.path, grid.variable, grid.direct, frame.time, z, slice(None), slice(None))


def compare(key, day, region, model):
    base = frame_on(key, day, root=SOURCE)
    method = ALGORITHMS[METHODS[key]]
    frames = model.history(base)
    history = history_for(base, method.history_days)
    leads = list(range(1, 8))
    weights = np.cos(np.deg2rad(service.GLOBAL_LAT[region[0]]).reshape(-1, 1))
    for depth in model.depths:
        started = perf_counter()
        planes = model.predict(frames, depth, leads, lambda: True)
        model_s = perf_counter() - started
        initial = read(base, depth)[region]
        algo_s = 0.
        for lead in leads:
            started = perf_counter()
            algorithm = _predict_layer(history, method, depth, lead, lambda: True)[region]
            algo_s += perf_counter() - started
            actual = read(frame_on(key, day + timedelta(days=lead), root=SOURCE), depth)[region]
            # Both prediction paths enforce exactly the persistence mask.
            yield depth, lead, actual, weights, {"persistence": initial, method.name: algorithm,
                                                model.name: planes[lead - 1][region]}
        del planes
        print(day, key, depth, f"algorithm_s={algo_s:.2f} model_s={model_s:.2f}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("origins", nargs="+", type=date.fromisoformat)
    parser.add_argument("--bbox", nargs=4, type=float, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    parser.add_argument("--model-id", default=CONFIG.run, help="Installed release ID")
    args = parser.parse_args()
    if args.model_id not in MODELS:
        parser.error("Select an installed release with --model-id")
    model = MODELS[args.model_id]
    if not args.name.replace("-", "").isalnum() or len(set(args.origins)) != len(args.origins):
        parser.error("Use an alphanumeric name and unique origin dates")
    start, end = SPLITS["test"]
    if any(d - timedelta(days=9) < start or d + timedelta(days=7) > end for d in args.origins):
        parser.error("All 10 input and 7 target days must be in the held-out test period")
    region = region_masks(args.bbox)
    path = WORK / f"{args.name}-backtest.json"
    if path.exists():
        raise FileExistsError(path)
    manifest = model.release / "manifest.json"
    release = json.loads(manifest.read_text(encoding="utf-8"))
    _, versions = verify_data(release["signature"], {k: [r] for k, r in release["models"].items()})
    scores = defaultdict(Score)
    for day in sorted(args.origins):
        # Independent trials. Prior-origin tendencies must not consume this day's spare capacity.
        service.BLOCKS = BlockCache(32 << 20, 256 << 20, 60)
        for key in METHODS:
            for depth, lead, actual, weights, fields in compare(key, day, region, model):
                for name, field in fields.items():
                    scores[key, depth, lead, name].add(field, actual, weights)
                    scores[key, None, None, name].add(field, actual, weights)
                del fields
    check_versions(versions)
    results = [dict(dataset=key, depth_m=z, lead=lead, method=name, **score.metrics())
               for (key, z, lead, name), score in scores.items()]
    report = dict(evaluation="deployed", origins=[str(d) for d in sorted(args.origins)],
                  bbox=args.bbox, splits=split_dates(), release=release, scores=results)
    WORK.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(path)


if __name__ == "__main__":
    main()
