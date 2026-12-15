"""Discover published forecast snapshots and resolve opaque IDs without client paths."""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from hashlib import sha256
import logging
from pathlib import Path

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import PROVIDERS
from server.datasets.preprocess import is_published_forecast


WEEK = timedelta(days=7)
log = logging.getLogger(__name__)


class UnknownBatch(Exception):
    pass


def _folders(dataset=None, provider=None, method=None, batch_date=None):
    root = service.DATA / "forecasts"
    for category, label in PROVIDERS.items():
        if provider is not None and provider != label:
            continue
        for key in FIELD_TYPES:
            if dataset is not None and dataset != key:
                continue
            for directory in sorted((root / category / key).glob("*")):
                if method is not None and method != directory.name:
                    continue
                if not directory.is_dir() or directory.resolve() != directory.absolute():
                    continue
                paths = [directory / batch_date.isoformat()] if batch_date else directory.glob("????-??-??")
                for path in paths:
                    try:
                        batch = date.fromisoformat(path.name)
                    except ValueError:
                        continue
                    if batch.isoformat() == path.name and path.is_dir() and path.resolve() == path.absolute():
                        yield key, label, batch, path


@lru_cache(maxsize=512)
def forecast_info(path, version, variable, day):
    with service.open_field(path) as ds:
        field = service.validate_field(ds, variable)
        if not is_published_forecast(ds, field, day):
            return None
        available = datetime.fromisoformat(ds.attrs["available_at"])
        run = ds.attrs.get("run_time")
        if available.tzinfo is None:
            return None
        if run:
            issued = datetime.fromisoformat(run)
            if issued.tzinfo is None or issued > available:
                return None
        return (field.time.values, field.depth.values, field.attrs.get("units"),
                service.direct_layout(ds, field), available, run)


def _published(path, variable, day):
    if not path.is_file() or path.resolve() != path.absolute():
        return None
    try:
        version = service.source_version(path)
        info = forecast_info(path, version, variable, day)
        if info is not None and version == service.source_version(path):
            return version, info
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        log.warning("Skipping unreadable forecast %s", path)


@dataclass
class Batch:
    identity: dict
    files: dict[str, tuple[Path, str, datetime]]

    def summary(self):
        return dict(self.identity, times=sorted(self.files),
                    versions={t: self.identity["forecast_id"] + "-" + v for t, (_, v, _) in self.files.items()})

    def grid(self, time):
        path, version, available = self.files[time]
        grid = service.prepare(path, version, self.identity["dataset_id"])
        return replace(grid, forecast=dict(self.identity, available_at=available.isoformat()),
                       available_times=tuple(sorted(self.files)), selected_time=time)


def _batches(dataset=None, provider=None, method=None, batch_date=None, forecast_id=None):
    now = datetime.now(UTC)
    today = now.date()
    for key, label, batch, folder in _folders(dataset, provider, method, batch_date):
        if not today - 2 * WEEK <= batch <= today:
            continue
        variable = FIELD_TYPES[key].variable
        # Identify a folder before opening any NCs. Different runs never share a timeline.
        digest = sha256(folder.relative_to(service.DATA).as_posix().encode()).hexdigest()[:20]
        prefix = f"fc_{batch:%Y%m%d}_{digest}_"
        if forecast_id is not None and not forecast_id.startswith(prefix):
            continue
        groups = {}
        for lead in range(1, 8):
            day = batch + timedelta(days=lead)
            if day < today - WEEK or day > today + WEEK:
                continue
            path = folder / service.daily_name(variable, day)
            published = _published(path, variable, day)
            if not published:
                continue
            version, (times, _, _, _, available, run) = published
            if available > now:
                continue
            for stamp in times.astype("datetime64[s]"):
                groups.setdefault(run, {})[str(stamp) + "Z"] = (path, version, available)
        for run, files in groups.items():
            identifier = prefix + sha256((run or "").encode()).hexdigest()[:16]
            if forecast_id is None or forecast_id == identifier:
                yield Batch(dict(forecast_id=identifier, dataset_id=key, variable=variable,
                                 provider=label, method=folder.parent.name, batch_date=batch.isoformat(),
                                 run_time=run), files)


def list_batches(dataset=None, provider=None, method=None, batch_date=None):
    entries = [b.summary() for b in _batches(dataset, provider, method, batch_date)]
    return sorted(entries, key=lambda b: (b["batch_date"], b["run_time"] or ""), reverse=True)


def resolve(dataset, forecast_id):
    try:
        batch_date = datetime.strptime(forecast_id.split("_")[1], "%Y%m%d").date()
    except (ValueError, IndexError):
        raise UnknownBatch from None
    batch = next(_batches(dataset, batch_date=batch_date, forecast_id=forecast_id), None)
    if not batch:
        raise UnknownBatch
    return batch


def grid_for(dataset, forecast_id, time):
    batch = resolve(dataset, forecast_id)
    return batch.grid(min(batch.files) if time is None else time)


@lru_cache(maxsize=64)
def _cached_slice(root, today, dataset, forecast_id, time, version):
    # Blocks share the manifest's exact snapshot. Never cache an unverified version.
    grid = grid_for(dataset, forecast_id, time)
    if grid.public_version != version:
        raise service.SourceChanged
    return grid


def field_grid(dataset, forecast_id, time, version):
    """Avoid a seven-file directory scan for every block of the same frame."""
    grid = _cached_slice(service.DATA, datetime.now(UTC).date(), dataset, forecast_id, time, version)
    path = grid.path
    if path.resolve() != path.absolute() or not path.is_file() or service.source_version(path) != grid.version:
        raise service.SourceChanged
    return grid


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
            published = _published(path, variable, day)
            if not published:
                continue
            with service.PUBLISH_LOCK:
                try:
                    if path.resolve() == path.absolute() and service.source_version(path) == published[0]:
                        path.unlink()
                except OSError as exc:
                    log.warning("Expiry deferred for %s (%s)", path.name, type(exc).__name__)
