"""Historical source backfill with live transfer and publication metrics."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, UTC
from email.utils import parsedate_to_datetime
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
import time

import numpy as np
from tqdm import tqdm

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.preprocess import publish_days, write_day
from server.datasets.sync import NATIVE_OPTIONS, load_native, present_layers, select_depths
from server.forecasting.models.zlb.features import DEPTHS
from .samples import FIRST, LAST, days, source, inspect_day
from .runtime import exclusive, free_mib, io_workers
from . import auxiliary
from .settings import AUXILIARY, CONFIG, ROOT, SOURCE, KEYS
from .progress import Progress, size

os.environ["COPERNICUSMARINE_USE_THREADS"] = "False"
os.environ["COPERNICUSMARINE_HTTPS_RETRIES"] = "1"


def missing(key, day):
    path = source(key, day)
    if key in AUXILIARY:
        if not path.exists():
            return auxiliary.levels(key)
        try:
            grid, indices = inspect_day(key, day)
            if all(service.wet_layer(path, grid.version, key, True, 0, z, grid.shape[0]) for z in indices):
                return ()
        except (OSError, ValueError, KeyError):
            pass
        return auxiliary.levels(key)
    if not path.exists():
        return DEPTHS
    grid, _ = inspect_day(key, day)
    stamp = np.datetime64(grid.times[0].removesuffix("Z"))
    found = present_layers(path, grid.version, FIELD_TYPES[key].variable, stamp, DEPTHS)
    return tuple(z for z in DEPTHS if service.layer_index(found, z) is None)


def retry_delay(error, attempt):
    """A limit on either HTTP status or the wrapped transport takes precedence."""
    delay = 10 * 2 ** attempt
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        response = getattr(error, "response", None)
        status = getattr(response, "status_code", None) or getattr(error, "status", None)
        meta = response.get("ResponseMetadata", {}) if isinstance(response, dict) else {}
        status = status or meta.get("HTTPStatusCode")
        message = str(error).lower()
        if status in (401, 403) or any(s in message for s in ("401", "403", "unauthorized", "forbidden")):
            raise SystemExit("Access denied. Check trainer/config.yaml credentials and Copernicus access.")
        if status == 429 or "429" in message or "too many requests" in message:
            delay = max(delay, 120 * 2 ** attempt)
        headers = meta.get("HTTPHeaders") or getattr(response, "headers", None) or getattr(error, "headers", {}) or {}
        header = headers.get("Retry-After") or headers.get("retry-after")
        if header:
            try:
                delay = max(delay, int(header))
            except ValueError:
                delay = max(delay, parsedate_to_datetime(header).timestamp() - time.time())
        error = error.__cause__ or error.__context__
    return delay


def select_day(field, key, day):
    wanted = missing(key, day)
    if not wanted:
        return None
    dates = field.time.values.astype("datetime64[D]")
    indices = np.flatnonzero(dates == np.datetime64(day))
    if len(indices) != 1:
        raise ValueError(f"No unique remote daily time for {key} {day}")
    stamp = field.time.values[indices[0]]
    if key not in AUXILIARY and source(key, day).exists():
        grid, _ = inspect_day(key, day)
        if np.datetime64(grid.times[0].removesuffix("Z")) != stamp:
            raise ValueError(f"Existing timestamp differs on {day}")
    levels = [service.layer_index(field.depth.values, z) for z in wanted]
    if None in levels:
        raise ValueError("Native depth mismatch")
    # Never materialize an entire date range or any intervening vertical layers.
    return field.isel(time=indices, depth=levels).transpose("time", "depth", "latitude", "longitude")


def read_day(field, progress, workers):
    started = time.monotonic()
    before = progress.received
    field = load_native(field, workers)
    transferred = progress.received - before
    if not np.isfinite(field.values).any(axis=(-1, -2)).all():
        raise OSError("Empty remote plane")
    return field, transferred, time.monotonic() - started


def publish(key, day, field, transferred, seconds):
    started = time.monotonic()
    folder = ROOT / "work" / "download"
    suffix = f".part_{day:%Y_%m_%d}.nc" if key in AUXILIARY else ".part"
    with NamedTemporaryFile(dir=folder, suffix=suffix, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        if key in AUXILIARY:
            auxiliary.publish(tmp, key, day, field)
        else:
            write_day(tmp, field, None, appendable_depth=True)
            publish_days(tmp, key, SOURCE / key, origin="copernicus")
    finally:
        tmp.unlink(missing_ok=True)
    if missing(key, day):
        raise OSError("Incomplete local publication")
    return (f"{day} {field.name} +{field.sizes['depth']} layers | S3 {size(transferred)} "
            f"({size(transferred/max(seconds, 0.01))}/s) | load {seconds:.1f}s | "
            f"publish {time.monotonic()-started:.1f}s | file {size(source(key, day).stat().st_size)}")


def pipeline(field, key, pending, pause, progress, workers):
    # Only one active Dask read pool. Keep at most one day ahead of the
    # serial NetCDF writer. Drain all reads before closing the remote store.
    future = None
    retries = progress.retries
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="next-day") as reader:
        def submit(day):
            if shutil.disk_usage(ROOT).free < 5 * 1024**3:
                raise SystemExit("Less than 5 GiB free. Free space and restart.")
            selection = select_day(field, key, day)
            if selection is None:
                return None
            return reader.submit(read_day, selection, progress, min(workers, io_workers()))

        while pending:
            day = pending[0]
            progress.stage(f"{day} {field.name} load")
            future = future or submit(day)
            if future is None:
                pending.pop(0)
                progress.complete(f"{day} {field.name} already complete")
                continue
            result = future.result()
            future = None
            if progress.retries > retries:
                workers = max(1, workers // 2)
                retries = progress.retries
                tqdm.write(f"S3 retries detected, reducing batch to {workers} workers")
            if not pause and len(pending) > 1 and free_mib() >= 2048:
                future = submit(pending[1])
            progress.stage(f"{day} publish" + (" + prefetch" if future else ""))
            message = publish(key, day, *result)
            del result
            pending.pop(0)
            progress.complete(message)
            if pause and progress.done < progress.total:
                progress.stage(f"Pause {pause}s")
                time.sleep(pause)


def run_batch(config, key, pending, pause, progress, workers):
    import copernicusmarine

    var = key if key in AUXILIARY else FIELD_TYPES[key].variable
    products = config.auxiliary if key in AUXILIARY else config.variables
    attempts = 0
    while pending:
        day = pending[0]
        batch_size = len(pending)
        try:
            progress.stage(f"{day} {var} open")
            opened = time.monotonic()
            with copernicusmarine.open_dataset(
                dataset_id=products[key], variables=[var],
                username=config.username, password=config.password.get_secret_value(),
                start_datetime=day.isoformat(), end_datetime=f"{pending[-1]}T23:59:59",
                # One native Zarr chunk per task. Auto grouping can combine
                # many unused depths/dates before the daily selection below.
                **NATIVE_OPTIONS,
            ) as ds:
                field = auxiliary.validate(ds, key) if key in AUXILIARY else service.validate_field(ds, var)
                actual = select_depths(field.depth.values, [0] if key == "zos" else [0, 200, 1200])
                expected = auxiliary.levels(key)
                if (not field.attrs.get("units") or len(actual) != len(expected)
                        or not np.allclose(actual, expected, rtol=0, atol=service.DEPTH_ATOL)):
                    raise SystemExit("Unexpected remote units/depths, check product version.")
                chunks = {k: max(v) for k, v in field.chunksizes.items()}
                tqdm.write(f"{var} opened in {time.monotonic()-opened:.1f}s | chunks {chunks} | workers {workers}")
                pipeline(field, key, pending, pause, progress, workers)
        except Exception as error:
            if not pending:
                raise
            if len(pending) < batch_size:
                attempts = 0
            day = pending[0]
            workers = max(1, workers // 2)
            delay = retry_delay(error, attempts)
            if isinstance(error, (ValueError, TypeError, KeyError)):
                raise
            if attempts >= 3 or getattr(error, "errno", None) == 28:
                raise SystemExit(f"Stopped at {key} {day}: {type(error).__name__}. "
                                 "Check product, network and disk, then rerun.") from None
            progress.stage(f"{day} {var} retry in {delay:.0f}s")
            tqdm.write(f"{key} {day} {type(error).__name__}, retry in {delay:.0f}s")
            time.sleep(delay)
            attempts += 1


def capacity_plan(jobs, dates):
    """Estimate compressed footprint from a few already validated local days."""
    estimate = 0
    for key, pending in jobs.items():
        if not pending:
            continue
        missing_days = set(pending)
        known = [day for day in dates if day not in missing_days]
        if not known:
            print(f"{key}: no local sample for size estimate")
            continue
        sizes = [source(key, day).stat().st_size for day in known[:14]]
        estimate += sum(sizes) / len(sizes) * len(pending)
    free = shutil.disk_usage(ROOT).free
    print(f"Estimated addition (sampled variables only): {size(estimate)} | free {size(free)} | reserve 5 GiB")
    if estimate + 5 * 1024**3 > free:
        print("WARNING: estimated space exceeds budget. Select fewer dates or variables.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, default=FIRST)
    parser.add_argument("--end", type=date.fromisoformat, default=LAST)
    parser.add_argument("--pause", type=int, default=0, help="Seconds between variable-days; positive disables prefetch")
    parser.add_argument("--workers", type=int, choices=range(1, 11), default=CONFIG.download.workers,
                        help="Max concurrent native blocks per day (auto up to 10)")
    parser.add_argument("--plan", action="store_true", help="Offline only")
    parser.add_argument("--variables", nargs="+", choices=(*KEYS, *AUXILIARY),
                        help="Default: temperature, salinity and enabled auxiliary inputs")
    args = parser.parse_args()
    if args.start > args.end or args.end >= datetime.now(UTC).date() or args.pause < 0:
        parser.error("Use an ordered historical range and --pause >= 0")
    dates = list(days(args.start, args.end))
    print(f"{SOURCE} | {len(dates)} days | {args.start} .. {args.end}")
    keys = tuple(dict.fromkeys(args.variables or (*KEYS, *CONFIG.experiment.auxiliary)))
    jobs = {key: [d for d in dates if missing(key, d)] for key in keys}
    for key, queue in jobs.items():
        print(f"{key}: {len(queue)} days pending")
    total = sum(map(len, jobs.values()))
    if total:
        capacity_plan(jobs, dates)
    if args.plan or not total:
        return
    progress = Progress(len(dates)*len(keys), total)
    conf = CONFIG.download
    if not conf.username or not conf.password.get_secret_value():
        raise SystemExit("Set download credentials in trainer/config.yaml")
    with exclusive(ROOT / "work" / "download"):
        with progress.running():
            for i in range(0, len(dates), 30):
                group = set(dates[i:i+30])
                for key in keys:
                    pending = [d for d in jobs[key] if d in group]
                    if pending:
                        run_batch(conf, key, pending, args.pause, progress, args.workers)
            progress.stage("Complete")
    print("Backfill complete.")


if __name__ == "__main__":
    main()
