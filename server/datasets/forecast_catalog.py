"""Discover published forecast snapshots and resolve opaque IDs without client paths."""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import logging
from pathlib import Path
from threading import Lock
from time import monotonic

import h5py
import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import PROVIDERS
from server.datasets.preprocess import forecast_attrs, is_published_forecast, layer_publications


WEEK = timedelta(days=7)
log = logging.getLogger(__name__)


class UnknownBatch(Exception):
    pass


def _folders():
    root = service.DATA / "forecasts"
    for category, label in PROVIDERS.items():
        for key in FIELD_TYPES:
            for directory in sorted((root / category / key).glob("*")):
                if not directory.is_dir() or directory.resolve() != directory.absolute():
                    continue
                for path in directory.glob("????-??-??"):
                    try:
                        batch = date.fromisoformat(path.name)
                    except ValueError:
                        continue
                    if batch.isoformat() == path.name and path.is_dir() and path.resolve() == path.absolute():
                        yield key, label, batch, path


@dataclass(frozen=True)
class ForecastDay:
    path: Path
    version: str
    run: str | None
    depths: tuple
    layers: dict[str, tuple]

    def available(self, time, depth):
        index = service.layer_index(self.depths, depth)
        return self.layers[time][index] if index is not None else None


def _daily_header(path, variable, day):
    """Fast directory listing for the writer's fixed layout. Reads and expiry still validate the NC."""
    with service.PUBLISH_LOCK, h5py.File(path, "r") as nc:
        if nc.attrs.get("ots_layout") != b"forecast-v1":
            return None
        data = nc[variable]
        coords = [nc[name] for name in ("time", "depth", "latitude", "longitude")]
        if (data.shape != tuple(len(axis) for axis in coords) or data.compression != "gzip"
                or data.compression_opts != 1 or not data.shuffle or data.dtype.kind != "f"
                or data.chunks != (1, 1, min(256, len(coords[2])), min(256, len(coords[3])))
                or coords[0].attrs.get("units") != b"seconds since 1970-01-01"
                or coords[1].attrs.get("units") != b"m"):
            raise ValueError("Invalid daily layout")
        service.validate_axis("latitude", coords[2][:], service.GLOBAL_LAT)
        service.validate_axis("longitude", coords[3][:], service.GLOBAL_LON)
        times = coords[0][:].astype("datetime64[s]")
        depths = coords[1][:]
        service.validate_levels(times, depths, variable, data.attrs.get("units", b"").decode())
        if not np.all(times.astype("datetime64[D]") == np.datetime64(day)):
            raise ValueError("Daily time mismatch")
        attrs = {key: nc.attrs[key].decode() for key in ("available_at", "layer_available_at")}
        if "run_time" in nc.attrs:
            attrs["run_time"] = nc.attrs["run_time"].decode()
        return times, depths, attrs


def forecast_info(path, version, variable, day, *, verify=False):
    header = None if verify else _daily_header(path, variable, day)
    if header is None:
        with service.open_field(path) as ds:
            field = service.validate_field(ds, variable)
            if not is_published_forecast(ds, field, day):
                return None
            header = field.time.values, field.depth.values, ds.attrs
    times, depths, attrs = header
    run = forecast_attrs(attrs).get("run_time")
    issued = datetime.fromisoformat(run) if run else None
    layers = {}
    for t, row in zip(times, layer_publications(attrs, len(times), len(depths)), strict=True):
        stamps = tuple(datetime.fromisoformat(v) if v else None for v in row)
        if any(v is not None and (v.tzinfo is None or (issued and issued > v)) for v in stamps):
            raise ValueError("Invalid layer publication time")
        layers[str(t.astype("datetime64[s]")) + "Z"] = stamps
    return ForecastDay(path, version, run, tuple(depths.tolist()), layers)


def _published(path, variable, day, previous=None, *, verify=False):
    try:
        if not path.is_file() or path.resolve() != path.absolute():
            return None
        version = service.source_version(path)
        if previous and previous.version == version:
            return previous
        info = forecast_info(path, version, variable, day, verify=verify)
        if info and version == service.source_version(path):
            return info
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError):
        log.warning("Skipping unreadable forecast %s", path.name)


@dataclass
class Batch:
    identity: dict
    files: dict[str, ForecastDay]

    def summary(self):
        prefix = self.identity["forecast_id"] + "-"
        return dict(self.identity, times=sorted(self.files),
                    versions={t: prefix + f.version for t, f in self.files.items()})

    def grid(self, time):
        entry = self.files[time]
        if service.source_version(entry.path) != entry.version:
            raise service.SourceChanged
        grid = service.prepare(entry.path, entry.version, self.identity["dataset_id"])
        layers = entry.layers[time]
        meta = dict(self.identity, available_at=min(v for v in layers if v).isoformat(),
                    layer_available_at=[v.isoformat() if v else None for v in layers])
        return replace(grid, forecast=meta, available_times=tuple(sorted(self.files)), selected_time=time)


class ForecastCatalog:
    """Keep exactly one metadata entry per active path. Serialize only directory rebuilds."""

    def __init__(self):
        self.lock = Lock()
        self.generation = None
        self.checked = 0
        self.files = {}
        self.batches = {}

    def read(self, *, force=False):
        with self.lock:
            now = datetime.now(UTC)
            today = now.date()
            generation = (service.DATA, today, service.forecast_revision)
            if not force and generation == self.generation and monotonic() - self.checked < 5:
                return self.batches
            files, batches = {}, {}
            for key, label, batch, folder in _folders():
                if not today - 2 * WEEK <= batch <= today:
                    continue
                variable = FIELD_TYPES[key].variable
                groups = {}
                for lead in range(1, 8):
                    day = batch + timedelta(days=lead)
                    if not today - WEEK <= day <= today + WEEK:
                        continue
                    path = folder / service.daily_name(variable, day)
                    item = _published(path, variable, day, self.files.get(path))
                    if not item:
                        continue
                    files[path] = item
                    for stamp, row in item.layers.items():
                        if any(v and v <= now for v in row):
                            groups.setdefault(item.run, {})[stamp] = item
                digest = sha256(folder.relative_to(service.DATA).as_posix().encode()).hexdigest()[:20]
                for run, group in groups.items():
                    identifier = f"fc_{batch:%Y%m%d}_{digest}_" + sha256((run or "").encode()).hexdigest()[:16]
                    identity = dict(forecast_id=identifier, dataset_id=key, variable=variable,
                                    provider=label, method=folder.parent.name,
                                    batch_date=batch.isoformat(), run_time=run)
                    batches[identifier] = Batch(identity, group)
            self.files, self.batches = files, batches
            self.generation, self.checked = generation, monotonic()
            return batches


catalog = ForecastCatalog()


def batches_for(dataset=None, provider=None, method=None, batch_date=None):
    filters = dict(dataset_id=dataset, provider=provider, method=method,
                   batch_date=batch_date.isoformat() if batch_date else None)
    matches = (batch for batch in catalog.read().values()
               if all(v is None or batch.identity[k] == v for k, v in filters.items()))
    return sorted(matches, key=lambda b: (b.identity["batch_date"], b.identity["run_time"] or ""),
                  reverse=True)


def list_batches(dataset=None, provider=None, method=None, batch_date=None):
    return [b.summary() for b in batches_for(dataset, provider, method, batch_date)]


def resolve(dataset, forecast_id, *, force=False):
    batch = catalog.read(force=force).get(forecast_id)
    if not batch or batch.identity["dataset_id"] != dataset:
        raise UnknownBatch
    return batch


def select_grid(dataset, time, forecast_id):
    if forecast_id is None:
        return service.current_grid(dataset, time)
    batch = resolve(dataset, forecast_id)
    time = min(batch.files) if time is None else time
    try:
        return batch.grid(time)
    except (service.SourceChanged, FileNotFoundError):
        return resolve(dataset, forecast_id, force=True).grid(time)


def expire_forecasts(today):
    """Only expire verified daily outputs older than the retained UTC valid dates."""
    for key, _, batch, folder in _folders():
        if batch >= today - WEEK:
            continue
        variable = FIELD_TYPES[key].variable
        for lead in range(1, 8):
            day = batch + timedelta(days=lead)
            if day >= today - WEEK:
                break
            path = folder / service.daily_name(variable, day)
            published = _published(path, variable, day, verify=True)
            if not published:
                continue
            with service.PUBLISH_LOCK:
                try:
                    if path.resolve() == path.absolute() and service.source_version(path) == published.version:
                        path.unlink()
                        service.forecast_revision += 1
                except OSError as exc:
                    log.warning("Expiry deferred for %s (%s)", path.name, type(exc).__name__)
