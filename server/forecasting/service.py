"""Server-side forecast orchestration. One bounded unit of work per idle poll."""

from datetime import UTC, datetime, timedelta
import logging
from threading import Lock
from time import monotonic

from server.forecasting.algorithms import ALGORITHMS
from server.forecasting.publish import publish
from server.forecasting.repository import destination, history_for, latest, missing_depths


log = logging.getLogger(__name__)


class ForecastService:
    def __init__(self, settings):
        self.settings = settings
        self.methods = [(key, ALGORITHMS[name]) for key, names in settings.algorithms.items()
                        for name in names]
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
                key, method = self.methods[index]
                try:
                    path = self._advance(key, method, idle)
                    if path:
                        return path
                except Exception as exc:
                    self._retry[index] = monotonic() + 60
                    log.warning("job=forecast dataset=%s method=%s failed=%s retry_s=60",
                                key, method.name, type(exc).__name__)
        finally:
            self._lock.release()
        return None

    def _advance(self, key, method, idle):
        now = datetime.now(UTC)
        horizon = self.settings.horizon_days
        base = latest(key, horizon, now)
        if base is None:
            return None
        # Missing source dates do not reset the lead time or create retrospective forecasts.
        for lead in range((now.date() - base.stamp.date()).days + 1, horizon + 1):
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
