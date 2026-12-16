"""Bounded-memory patch sampling. Every target day stays inside its own split."""
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from datetime import timedelta
import hashlib
import multiprocessing
import os

import h5py
import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.forecasting.models.zlb.features import DEPTHS, SIZE, encode
from .runtime import free_mib
from .settings import KEYS, SOURCE, SPLITS

LAT = service.GLOBAL_LAT
LON = service.GLOBAL_LON


FIRST = SPLITS["train"][0]
LAST = SPLITS["test"][1]


def days(start=FIRST, end=LAST):
    for n in range((end - start).days + 1):
        yield start + timedelta(days=n)


def source(key, day):
    return SOURCE / key / service.daily_name(FIELD_TYPES[key].variable, day)


def inspect_day(key, day):
    path = source(key, day)
    grid = service.prepare(path, service.source_version(path), key)
    if not grid.direct or len(grid.times) != 1 or not grid.units:
        raise ValueError(f"Expected a single standardized daily field: {path}")
    return grid, tuple(service.layer_index(grid.depths, z) for z in DEPTHS)


def split_dates():
    return {name: [v.isoformat() for v in bounds] for name, bounds in SPLITS.items()}


def check_versions(versions):
    for path, version in versions.items():
        if service.source_version(path) != version:
            raise ValueError(f"Dataset changed while in use: {path.name}")


def catalog(key, *, legacy=False, versions=None):
    """Keep legacy identity checks local. New runs hash the actual daily files."""
    files = {}
    utc = None
    digest = hashlib.sha256()
    units = set()
    result = {}
    for split, bounds in SPLITS.items():
        entries = []
        for d in days(*bounds):
            path = source(key, d)
            if not path.is_file():
                raise SystemExit(f"Missing {path}. Run trainer/train.cmd download before training.")
            grid, indices = inspect_day(key, d)
            if None in indices:
                raise SystemExit(f"{path.name}: incomplete depths. Run trainer/train.cmd download.")
            stamp = grid.times[0][11:]
            if utc is not None and utc != stamp:
                raise ValueError(f"{key} {d}: UTC time {stamp}, expected {utc}")
            utc = stamp
            for level in indices:
                if not service.wet_layer(path, grid.version, grid.variable, grid.direct, 0, level, grid.shape[0]):
                    raise ValueError(f"{key} {d} {utc}: empty depth {grid.depths[level]} m")
            if not legacy:
                with path.open("rb") as stream:
                    files[d.isoformat()] = hashlib.file_digest(stream, "sha256").hexdigest()
            if service.source_version(path) != grid.version:
                raise ValueError(f"{path.name} changed while checking data")
            if versions is not None:
                versions[path] = grid.version
            units.add(grid.units)
            digest.update(f"{d}:{grid.version}:{indices}".encode())
            entries.append((path, indices, d))
        result[split] = entries
    if len(units) != 1:
        raise SystemExit(f"Mixed units for {key}: {units}")
    unit = units.pop()
    identity = digest.hexdigest() if legacy else dict(variable=FIELD_TYPES[key].variable,
                                                      units=unit, utc=utc, depths=list(DEPTHS), sha256=files)
    return result, identity, unit


def verify_data(signature, records):
    legacy = isinstance(signature.get("splits"), str)
    if signature.get("splits") != (str(SPLITS) if legacy else split_dates()):
        raise ValueError("Training, validation or test dates changed since training")
    data, versions = {}, {}
    for key in KEYS:
        data[key], identity, units = catalog(key, legacy=legacy, versions=versions)
        if signature.get(key) != identity or any(r["units"] != units for r in records[key]):
            raise ValueError(f"Training data or units changed for {key}")
    check_versions(versions)
    return data, versions


def window(data, rng):
    start = int(rng.integers(len(data) - 13))
    return data[start:start + 14]


def read_patch(field, level, row, col):
    # Periodic longitude. No north-south wrap.
    rows = slice(row, row + SIZE)
    block = field[0, level, rows, col:col+SIZE]
    if block.shape[1] < SIZE:
        block = np.concatenate((block, field[0, level, rows, :SIZE-block.shape[1]]), axis=1)
    return block.astype(np.float32, copy=False)


def location(rng):
    return int(rng.integers(len(LAT)-SIZE+1)), int(rng.integers(len(LON)))


def normalization(key, data, count=48):
    """Estimate per-depth scales using only train dates and finite ocean cells."""
    rng = np.random.default_rng(421)
    totals = np.zeros((3, 3))
    for i in np.linspace(0, len(data)-1, count, dtype=int):
        path, levels, _ = data[i]
        with h5py.File(path, "r") as nc:
            var = nc[FIELD_TYPES[key].variable]
            for _ in range(4):
                row, col = location(rng)
                for z, level in enumerate(levels):
                    a = read_patch(var, level, row, col)
                    a = a[np.isfinite(a)].astype(np.float64)
                    totals[z] += (len(a), a.sum(), (a*a).sum())
    n, total, squared = totals.T
    if not n.all():
        raise ValueError(f"{key}: no valid samples for a depth")
    means = total / n
    scales = np.sqrt(np.maximum(squared/n - means**2, 1e-8))
    return list(zip(means.tolist(), scales.tolist()))


def features(values, day, z, row, col, stats):
    _, scale = stats[z]
    ok = np.isfinite(values)
    valid = ok[6:7] & ok[7:]
    if valid.sum() < 0.10 * valid.size or not valid.any(axis=(1, 2)).all():
        return None
    lat = LAT[row:row+SIZE, None]
    lon = LON[(col + np.arange(SIZE)) % len(LON)]
    x = encode(values[:7], day, DEPTHS[z], lat[:, 0], lon, stats[z])
    y = np.where(valid, (values[7:]-values[6])/scale, 0).astype(np.float32)
    w = (valid*np.cos(np.deg2rad(lat))).astype(np.float32)
    return x, y, w, z, scale


def batches(key, data, stats, seed, steps, batch, offset=0):
    """Reuse 14 open handles for up to 4 steps. Limit chunk cache and skip mostly land patches."""
    rng = np.random.default_rng(seed)
    var = FIELD_TYPES[key].variable
    for start in range(0, steps, 4):
        sequence = window(data, rng)
        with ExitStack() as stack:
            fields = [stack.enter_context(h5py.File(p, "r", rdcc_nbytes=2**20))[var]
                      for p, _, _ in sequence]
            for step in range(start, min(start+4, steps)):
                items = []
                for k in range(batch):
                    z = (offset+step*batch+k) % 3
                    layers = [entry[1][z] for entry in sequence]
                    for _ in range(100):
                        row, col = location(rng)
                        base = read_patch(fields[6], layers[6], row, col)
                        if np.isfinite(base).mean() < 0.10:
                            continue
                        values = np.stack([base if j == 6 else read_patch(f, layers[j], row, col)
                                           for j, f in enumerate(fields)])
                        item = features(values, sequence[6][2], z, row, col, stats)
                        if item is not None:
                            items.append(item)
                            break
                    else:
                        raise ValueError(f"No valid wet patches for {var}, {sequence[6][2]}, {DEPTHS[z]}m")
                yield tuple(np.stack(a) for a in zip(*items))


_BUFFERS = None


def _init_worker(buffers):
    global _BUFFERS
    _BUFFERS = buffers


def _views(buf, count):
    payload = np.frombuffer(buf, np.float32)
    offset = 0
    for width in (20, 7, 7):
        length = count * width * SIZE * SIZE
        yield payload[offset:offset+length].reshape(count, width, SIZE, SIZE)
        offset += length


def _fill(slot, key, sequence, stats, seed, count, offset):
    batch = next(batches(key, sequence, stats, seed, 1, count, offset=offset))
    for target, source in zip(_views(_BUFFERS[slot], count), batch[:3]):
        np.copyto(target, source)
    return batch[3:]


class PatchLoader:
    def __init__(self, batch, requested):
        self.batch = batch
        cores = os.cpu_count() or 4
        # Include worker imports, HDF5 caches, staging arrays and shared slots.
        ram_limit = max(0, (free_mib() - 1280) // (210 + 8*batch))
        self.workers = min(requested, max(0, cores-2), ram_limit, 10)
        self.pool = None
        self.slots = []
        print(f"Patch workers: {self.workers}, available RAM: {free_mib()} MiB")
        if self.workers:
            ctx = multiprocessing.get_context("spawn")
            self.slots = [ctx.RawArray("f", batch*34*SIZE*SIZE) for _ in range(self.workers+1)]
            self.pool = ProcessPoolExecutor(max_workers=self.workers, mp_context=ctx,
                                            initializer=_init_worker, initargs=(self.slots,))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)

    def stream(self, key, data, stats, seed, steps):
        # Input dates, depth order and random crops are independent of worker timing.
        rng = np.random.default_rng(seed)
        queue = deque()
        free = deque(range(len(self.slots)))
        for step in range(steps):
            start = int(rng.integers(len(data)-13))
            args = (key, data[start:start+14], stats, int(rng.integers(2**32)),
                    self.batch, step*self.batch)
            if not self.pool:
                yield next(batches(*args[:4], 1, self.batch, offset=args[-1]))
                continue
            slot = free.popleft()
            queue.append((slot, self.pool.submit(_fill, slot, *args)))
            if free and step+1 < steps:
                continue
            while queue:
                slot, future = queue.popleft()
                # The caller finishes all reads before requesting another batch.
                yield (*_views(self.slots[slot], self.batch), *future.result())
                free.append(slot)
                if step+1 < steps:
                    break
