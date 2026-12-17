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
from server.forecasting.models.zlb.features import DEPTHS, SIZE, encode, masked_history
from .runtime import free_mib
from . import auxiliary
from .settings import AUXILIARY, KEYS, SOURCE, SPLITS

LAT = service.GLOBAL_LAT
LON = service.GLOBAL_LON


FIRST = SPLITS["train"][0]
LAST = SPLITS["test"][1]


def days(start=FIRST, end=LAST):
    for n in range((end - start).days + 1):
        yield start + timedelta(days=n)


def source(key, day):
    if key in AUXILIARY:
        return auxiliary.path_for(key, day)
    return SOURCE / key / service.daily_name(FIELD_TYPES[key].variable, day)


def inspect_day(key, day):
    path = source(key, day)
    if key in AUXILIARY:
        return auxiliary.inspect(path, key, day)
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


def catalog(key, *, versions=None):
    """Identify the training data by the SHA-256 of each daily file."""
    files = {}
    utc = None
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
            with path.open("rb") as stream:
                files[d.isoformat()] = hashlib.file_digest(stream, "sha256").hexdigest()
            if service.source_version(path) != grid.version:
                raise ValueError(f"{path.name} changed while checking data")
            if versions is not None:
                versions[path] = grid.version
            units.add(grid.units)
            entries.append((path, indices, d))
        result[split] = entries
    if len(units) != 1:
        raise SystemExit(f"Mixed units for {key}: {units}")
    unit = units.pop()
    identity = dict(variable=grid.variable, units=unit, utc=utc,
                    depths=list(auxiliary.levels(key)), sha256=files)
    return result, identity, unit


def attach_inputs(data, signature, versions, *, verify=False):
    """Align within one UTC day and split. Store references, never input tensors."""
    spec = signature["experiment"]
    extra = spec["auxiliary"]
    for key in extra:
        data[key], identity, _ = catalog(key, versions=versions)
        if verify and identity != signature[key]:
            raise ValueError(f"Auxiliary data changed for {key}")
        signature[key] = identity
    if len({signature[k]["utc"] for k in data}) != 1:
        raise ValueError("Inconsistent UTC time across model inputs")
    for key, other in zip(KEYS, reversed(KEYS)):
        inputs = (other, *extra)
        for split, entries in data[key].items():
            for i, (path, indices, day) in enumerate(entries):
                side = {}
                for k in inputs:
                    p, layers, stamp = data[k][split][i][:3]
                    if day != stamp:
                        raise ValueError(f"Misaligned {k} on {day}")
                    side[k] = (p, layers)
                entries[i] = (path, indices, day, side)


def verify_data(signature, records):
    if signature.get("splits") != split_dates():
        raise ValueError("Training, validation or test dates changed since training")
    data, versions = {}, {}
    for key in KEYS:
        data[key], identity, units = catalog(key, versions=versions)
        if signature.get(key) != identity or any(r["units"] != units for r in records[key]):
            raise ValueError(f"Training data or units changed for {key}")
    attach_inputs(data, signature, versions, verify=True)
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
    totals = np.zeros((len(auxiliary.levels(key)), 3))
    for i in np.linspace(0, len(data)-1, count, dtype=int):
        path, levels, _ = data[i][:3]
        with h5py.File(path, "r") as nc:
            var = nc[key if key in AUXILIARY else FIELD_TYPES[key].variable]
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


def history_inputs(stack, sequence):
    result = {}
    for key in sequence[0][3]:
        var = key if key in AUXILIARY else FIELD_TYPES[key].variable
        rows = []
        for entry in sequence[:7]:
            path, layers = entry[3][key]
            field = stack.enter_context(h5py.File(path, "r", rdcc_nbytes=2**20))[var]
            rows.append((field, layers))
        result[key] = rows
    return result


def augment(x, inputs, stats, z, row, col):
    parts = [x]
    for key, rows in inputs.items():
        level = 0 if key == "zos" else z
        values = np.stack([read_patch(f, layers[level], row, col) for f, layers in rows])
        parts.extend(masked_history(values, stats[key][level]))
    return np.concatenate(parts)


def focused_location(rng, fields, layers):
    # Rank a small set of wet candidates by fronts, recent change or coastline.
    mode = rng.choice(3, p=(.50, .375, .125))
    best = None
    for _ in range(4):
        row, col = location(rng)
        base = read_patch(fields[6], layers[6], row, col)
        ocean = np.isfinite(base)
        if ocean.mean() < .10:
            continue
        if mode == 0:
            delta = np.concatenate([np.diff(base, axis=i).ravel() for i in (0, 1)])
        elif mode == 1:
            delta = base - read_patch(fields[5], layers[5], row, col)
        else:
            delta = np.concatenate([np.diff(ocean, axis=i).ravel() for i in (0, 1)])
        valid = delta[np.isfinite(delta)]
        if valid.size:
            score = np.abs(valid).mean()
            if best is None or score > best[0]:
                best = (score, row, col)
    return location(rng) if best is None else best[1:]


def batches(key, data, stats, seed, steps, batch, offset=0, focus=0):
    """Reuse 14 open handles for up to 4 steps. Limit chunk cache and skip mostly land patches."""
    rng = np.random.default_rng(seed)
    var = FIELD_TYPES[key].variable
    for start in range(0, steps, 4):
        sequence = window(data, rng)
        with ExitStack() as stack:
            fields = [stack.enter_context(h5py.File(item[0], "r", rdcc_nbytes=2**20))[var]
                      for item in sequence]
            inputs = history_inputs(stack, sequence)
            primary = stats[key]
            for step in range(start, min(start+4, steps)):
                items = []
                for k in range(batch):
                    z = (offset+step*batch+k) % 3
                    layers = [entry[1][z] for entry in sequence]
                    targeted = focus > 0 and rng.random() < focus
                    for attempt in range(100):
                        row, col = (focused_location(rng, fields, layers)
                                    if targeted and not attempt else location(rng))
                        base = read_patch(fields[6], layers[6], row, col)
                        if np.isfinite(base).mean() < 0.10:
                            continue
                        values = np.stack([base if j == 6 else read_patch(f, layers[j], row, col)
                                           for j, f in enumerate(fields)])
                        item = features(values, sequence[6][2], z, row, col, primary)
                        if item is not None:
                            item = (augment(item[0], inputs, stats, z, row, col), *item[1:])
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
    for width in (payload.size // (count * SIZE * SIZE) - 14, 7, 7):
        length = count * width * SIZE * SIZE
        yield payload[offset:offset+length].reshape(count, width, SIZE, SIZE)
        offset += length


def _fill(slot, key, sequence, stats, seed, count, offset, focus):
    batch = next(batches(key, sequence, stats, seed, 1, count, offset=offset, focus=focus))
    for target, source in zip(_views(_BUFFERS[slot], count), batch[:3]):
        np.copyto(target, source)
    return batch[3:]


class PatchLoader:
    def __init__(self, batch, requested, channels):
        self.batch = batch
        cores = os.cpu_count() or 4
        # Include worker imports, HDF5 caches, staging arrays and shared slots.
        slot_size = batch * (channels + 14) * SIZE * SIZE
        ram_limit = max(0, (free_mib() - 1280) // (210 + 4*slot_size*4//2**20))
        self.workers = min(requested, max(0, cores-2), ram_limit, 10)
        self.pool = None
        self.slots = []
        print(f"Patch workers: {self.workers}, available RAM: {free_mib()} MiB")
        if self.workers:
            ctx = multiprocessing.get_context("spawn")
            self.slots = [ctx.RawArray("f", slot_size) for _ in range(self.workers+1)]
            self.pool = ProcessPoolExecutor(max_workers=self.workers, mp_context=ctx,
                                            initializer=_init_worker, initargs=(self.slots,))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)

    def stream(self, key, data, stats, seed, steps, focus=0):
        # Input dates, depth order and random crops are independent of worker timing.
        rng = np.random.default_rng(seed)
        queue = deque()
        free = deque(range(len(self.slots)))
        for step in range(steps):
            start = int(rng.integers(len(data)-13))
            args = (key, data[start:start+14], stats, int(rng.integers(2**32)),
                    self.batch, step*self.batch, focus)
            if not self.pool:
                yield next(batches(*args[:4], 1, self.batch, offset=args[-2], focus=focus))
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
