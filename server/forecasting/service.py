"""Server-side forecast orchestration. One bounded unit of work per idle poll."""

from datetime import UTC, datetime, timedelta
import logging
from tempfile import TemporaryFile
from threading import Lock
from time import monotonic

import numpy as np

from server.datasets import service as grids
from server.datasets.preprocess import require_space
from server.forecasting.algorithms import ALGORITHMS
from server.forecasting.models import MODELS
from server.forecasting.publish import publish
from server.forecasting.repository import destination, history_for, latest, missing_depths


log = logging.getLogger(__name__)


class ForecastService:
    def __init__(self, settings, *, reserve_mib=512, awaiting_source=lambda key: False):
        self.reserve = reserve_mib
        self.awaiting_source = awaiting_source
        self._states = {}
        self._active = None
        self.settings = settings
        self.methods = [(key, registry[name], provider)
                        for provider, registry, configured in (("algorithm", ALGORITHMS, settings.algorithms),
                                                              ("model", MODELS, settings.models))
                        for key, names in configured.items() for name in names]
        self._lock = Lock()
        self._next = 0
        self._retry = {}

    def _status(self, key, method, state, detail=""):
        identity = key, method.name
        if self._states.get(identity) != (state, detail):
            self._states[identity] = state, detail
            log.info("job=forecast dataset=%s method=%s state=%s %s", key, method.name, state, detail)

    def close(self):
        with self._lock:
            self._discard()

    def _discard(self):
        if self._active:
            self._active.close()
            self._active = None

    def run_once(self, idle):
        """Round robin across methods. Existing NC files are the restart checkpoint."""
        if not self.settings.enabled or not idle() or not self._lock.acquire(blocking=False):
            return None
        try:
            for _ in self.methods:
                if not idle():
                    break
                index = self._next
                self._next = (index + 1) % len(self.methods)
                if self._retry.get(index, 0) > monotonic():
                    continue
                key, method, provider = self.methods[index]
                inputs = method.inputs(key) if provider == "model" else (key,)
                if any(self.awaiting_source(k) for k in inputs):
                    self._status(key, method, "waiting_source_sync")
                    continue
                if provider == "model" and self._active and self._active.owner != (key, method.name):
                    self._status(key, method, "queued", f"active={self._active.owner}")
                    continue
                try:
                    path = self._advance(key, method, provider,
                                         lambda inputs=inputs: not any(self.awaiting_source(k) for k in inputs) and idle())
                    if path:
                        return path
                except Exception as exc:
                    self._states.pop((key, method.name), None)
                    if provider == "model":
                        self._discard()
                    self._retry[index] = monotonic() + 60
                    log.warning("job=forecast dataset=%s method=%s failed=%s retry_s=60",
                                key, method.name, type(exc).__name__)
        finally:
            self._lock.release()
        return None

    def _advance(self, key, method, provider, idle):
        now = datetime.now(UTC)
        horizon = self.settings.horizon_days
        base = latest(key, horizon, now, self.settings.allowed_sources)
        if base is None:
            self._status(key, method, "waiting_source", f"no eligible source in last {horizon} UTC days")
            if provider == "model":
                self._discard()
            return None
        # Missing source dates do not reset the lead time or create retrospective forecasts.
        leads = range((now.date() - base.stamp.date()).days + 1, horizon + 1)
        if provider == "model":
            return self._model(base, method, leads, idle)
        for lead in leads:
            valid = base.stamp + timedelta(days=lead)
            target = destination(base, method.name, valid)
            depths = missing_depths(target, base, valid)
            if not depths:
                continue
            start = monotonic()
            frames = history_for(base, method.history_days, self.settings.allowed_sources)
            self._status(key, method, "running", f"run={base.stamp.date()} valid={valid.date()}")
            if publish(frames, method, valid, depths, target, idle, reserve_mib=self.reserve):
                log.info("job=forecast dataset=%s method=%s run=%s valid=%s layers=%d elapsed_s=%.3f",
                         key, method.name, base.stamp, valid, len(depths), monotonic() - start)
                return target
            self._status(key, method, "deferred")
            return None
        self._status(key, method, "complete", f"run={base.stamp.date()}")
        return None

    def _model(self, base, method, leads, idle):
        key = base.grid.dataset_id
        frames = method.history(base, self.settings.allowed_sources)
        signature = tuple((f.grid.path, f.grid.version, f.time) for f in frames), tuple(leads)
        if self._active and self._active.signature != signature:
            self._discard()
        if len(frames) != method.history_days * len(method.inputs(key)):
            expected = [base.stamp.date() - timedelta(days=i) for i in reversed(range(method.history_days))]
            details = []
            for source in method.inputs(key):
                available = {f.stamp.date() for f in frames if f.grid.dataset_id == source}
                gaps = ",".join(str(day) for day in expected if day not in available)
                if gaps:
                    details.append(f"{source} days={len(available)}/{method.history_days} missing_or_incompatible={gaps}")
            self._status(key, method, "waiting_history", f"utc={base.stamp.time()} " + " ".join(details))
            return None
        if not self._active:
            supported = [z for z in base.grid.depths if grids.layer_index(method.depths, z) is not None]
            if not supported:
                self._status(key, method, "unsupported_depths", f"run={base.stamp.date()} depths={base.grid.depths}")
                return None
            missing = {z: [f"{f.grid.dataset_id}@{f.stamp.date()}" for f in frames if not f.has_depth(z)]
                       for z in supported}
            gaps = {z: days for z, days in missing.items() if days}
            eligible = set(supported) - set(gaps)
            detail = f"run={base.stamp.date()} missing_or_empty_layers={gaps}"
            if not eligible:
                self._status(key, method, "waiting_layers", detail)
                return None
            pending = {}
            for lead in leads:
                valid = base.stamp + timedelta(days=lead)
                path = destination(base, method.name, valid, "model")
                depths = [z for z in missing_depths(path, base, valid) if z in eligible]
                if depths:
                    pending[lead] = (valid, path, depths)
            if not pending:
                self._status(key, method, "waiting_layers" if gaps else "complete", detail)
                return None
            self._status(key, method, "running", f"{detail} leads={list(pending)}")
            self._active = ModelBatch(frames, method, pending, signature,
                                      self.settings.model_memory_mib, self.reserve)
        path = self._active.advance(idle)
        if not self._active.pending:
            self._discard()
        return path


class ModelBatch:
    """One private seekable spool per worker. Only closed daily NC files are public."""

    def __init__(self, frames, method, pending, signature, budget, reserve):
        grid = frames[-1].grid
        self.owner = grid.dataset_id, method.name
        self.frames, self.method, self.pending = frames, method, pending
        self.signature, self.reserve = signature, reserve
        self.shape = grid.shape
        self.dtype = np.dtype("f4" if grid.itemsize == 4 else "f8")
        height, width = self.shape
        plane_size = height * width * self.dtype.itemsize
        estimate = method.working_bytes(frames, len(pending))
        if estimate > budget << 20:
            log.warning("job=model required_mib=%d budget_mib=%d", (estimate + 2**20 - 1) >> 20, budget)
            raise MemoryError("Increase forecasting.model_memory_mib")
        self.offsets = {}
        for lead, (_, _, depths) in pending.items():
            for depth in depths:
                self.offsets[lead, depth] = len(self.offsets) * plane_size
        folder = grids.DATA / "downloading"
        folder.mkdir(parents=True, exist_ok=True)
        size = len(self.offsets) * plane_size
        require_space(folder, size + 2 * plane_size * max(len(d) for _, _, d in pending.values()), reserve)
        self.spool = TemporaryFile(dir=folder)
        self.folder = folder
        self.idle = None
        self.compute_seconds = 0.
        self.stream = self._compute()
        self.pauses = 0
        self.started = monotonic()
        log.info("job=model dataset=%s spool_bytes=%d estimated_array_bytes=%d", grid.dataset_id, size, estimate)

    def close(self):
        self.stream.close()
        self.spool.close()

    def _compute(self):
        for depth in dict.fromkeys(z for _, z in self.offsets):
            leads = [lead for lead, z in self.offsets if z == depth]
            milestone = 25
            require_space(self.folder, len(leads) * self.shape[0] * self.shape[1] * self.dtype.itemsize,
                          self.reserve)
            for item in self.method.bands(self.frames, depth, leads, lambda: self.idle()):
                if item is None:
                    yield True
                    continue
                row, band = item
                for lead, values in zip(leads, band, strict=True):
                    self.spool.seek(self.offsets[lead, depth] + row * self.shape[1] * self.dtype.itemsize)
                    self.spool.write(memoryview(values).cast("B"))
                if (row + band.shape[1]) * 100 >= milestone * self.shape[0]:
                    log.info("job=model dataset=%s method=%s depth_m=%.3f progress=%d%%",
                             *self.owner, depth, milestone)
                    milestone += 25
        self.spool.flush()

    def _read(self, lead, depth):
        self.spool.seek(self.offsets[lead, depth])
        plane = np.empty(self.shape, self.dtype)
        if self.spool.readinto(plane) != plane.nbytes:
            raise OSError("Incomplete model spool")
        return plane

    def advance(self, idle):
        self.idle = idle
        started = monotonic()
        paused = next(self.stream, False)
        self.compute_seconds += monotonic() - started
        if paused:
            self.pauses += 1
            log.info("job=model dataset=%s pauses=%d", self.owner[0], self.pauses)
            return None
        published = None
        for lead in list(self.pending):
            valid, path, depths = self.pending[lead]
            if not idle() or not publish(self.frames, self.method, valid, depths, path, idle,
                                         prediction=lambda z: self._read(lead, z), reserve_mib=self.reserve):
                break
            published = path
            del self.pending[lead]
            log.info("job=model dataset=%s method=%s day=%s layers=%d pauses=%d compute_s=%.3f wall_s=%.3f",
                     *self.owner, valid.date(), len(depths), self.pauses, self.compute_seconds,
                     monotonic() - self.started)
        return published
