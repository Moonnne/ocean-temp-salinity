"""Server-side forecast orchestration. One bounded unit of work per idle poll."""

from datetime import UTC, datetime, timedelta
import logging
from threading import Lock
from time import monotonic

from server.forecasting.algorithms import ALGORITHMS
from server.datasets import service as grids
from server.forecasting.models import MODELS
from server.forecasting.publish import publish
from server.forecasting.repository import destination, history_for, latest, missing_depths


log = logging.getLogger(__name__)


class ForecastService:
    def __init__(self, settings):
        self.settings = settings
        self.methods = [(key, registry[name], provider)
                        for provider, registry, configured in (("algorithm", ALGORITHMS, settings.algorithms),
                                                              ("model", MODELS, settings.models))
                        for key, names in configured.items() for name in names]
        self._lock = Lock()
        self._next = 0
        self._retry = {}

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
                try:
                    path = self._advance(key, method, provider, idle)
                    if path:
                        return path
                except Exception as exc:
                    self._retry[index] = monotonic() + 60
                    log.warning("job=forecast dataset=%s method=%s failed=%s retry_s=60",
                                key, method.name, type(exc).__name__)
        finally:
            self._lock.release()
        return None

    def _advance(self, key, method, provider, idle):
        now = datetime.now(UTC)
        horizon = self.settings.horizon_days
        base = latest(key, horizon, now)
        if base is None:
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
            frames = history_for(base, method.history_days)
            if publish(frames, method, valid, depths, target, idle):
                log.info("job=forecast dataset=%s method=%s run=%s valid=%s layers=%d elapsed_s=%.3f",
                         key, method.name, base.stamp, valid, len(depths), monotonic() - start)
                return target
            break
        return None

    @staticmethod
    def _model(base, method, leads, idle):
        frames = history_for(base, method.history_days)
        if len(frames) != method.history_days:
            return None
        pending = {}
        for lead in leads:
            valid = base.stamp + timedelta(days=lead)
            path = destination(base, method.name, valid, "model")
            for depth in missing_depths(path, base, valid):
                if (grids.layer_index(method.depths, depth) is not None
                        and all(grids.layer_index(f.grid.depths, depth) is not None for f in frames)):
                    pending.setdefault(depth, {})[lead] = (valid, path)
        if not pending:
            return None

        depth, jobs = next(iter(pending.items()))
        start = monotonic()
        planes = method.predict(frames, depth, list(jobs), idle)
        if planes is None:
            return None
        published = None
        for (valid, path), plane in zip(jobs.values(), planes, strict=True):
            if not idle() or not publish(frames, method, valid, [depth], path, idle, prediction=plane):
                break
            published = path
        if published:
            log.info("job=forecast dataset=%s method=%s run=%s depth=%s last=%s elapsed_s=%.3f",
                     base.grid.dataset_id, method.name, base.stamp, depth, published.name, monotonic() - start)
        return published
