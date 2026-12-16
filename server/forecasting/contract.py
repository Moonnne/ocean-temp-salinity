"""Numerical contract shared by the worker and offline evaluation."""

from collections.abc import Callable
from dataclasses import dataclass
import logging

import numpy as np


def finalize(result, base, variable, method, lead):
    """Enforce the native mask and physical lower bound in every inference path."""
    if result.shape != base.shape or not np.array_equal(np.isfinite(result), np.isfinite(base)):
        raise ValueError("Prediction changed the source grid or mask")
    if variable == "so":
        count = np.count_nonzero(result < 0)
        if count:
            logging.getLogger(__name__).info("method=%s lead=%d negative_salt_clipped=%d", method, lead, count)
            np.maximum(result, 0, out=result)
    return result


@dataclass(frozen=True)
class History:
    """One depth, aligned on the source grid. Days are actual UTC offsets ending at zero."""

    values: np.ndarray  # (time, latitude, longitude), oldest first
    days: np.ndarray
    latitude: np.ndarray
    longitude: np.ndarray
    depth_m: float
    variable: str
    units: str
    cyclic: bool = True


@dataclass(frozen=True)
class Algorithm:
    name: str
    history_days: int
    halo: int
    estimate: Callable[[History], np.ndarray]
    multiplier: Callable[[int], float]
    min_samples: int = 1

    def fallback_count(self, history, center):
        if self.min_samples == 1:
            return 0
        # recent_change uses exactly the last two available fields.
        values = history.values[:, center]
        if self.min_samples == 2:
            values = values[-2:]
        count = np.isfinite(values).sum(axis=0)
        return int(np.count_nonzero(np.isfinite(values[-1]) & (count < self.min_samples)))

    def fit(self, history: History) -> np.ndarray:
        days = history.days
        if not len(days) or days[-1] != 0 or np.any(np.diff(days) <= 0):
            raise ValueError("Expected distinct increasing day offsets ending at zero")
        if history.values.shape != (len(days), len(history.latitude), len(history.longitude)):
            raise ValueError("History coordinates and data disagree")
        delta = self.estimate(history)
        if delta.shape != history.values.shape[1:]:
            raise ValueError("Invalid tendency grid")
        return delta.astype(history.values.dtype, copy=False)

    def project(self, base, delta, lead, variable):
        if not 1 <= lead <= 7:
            raise ValueError("Expected a lead of 1 to 7 days")
        result = np.asarray(base + self.multiplier(lead) * delta, dtype=base.dtype)
        return finalize(result, base, variable, self.name, lead)

    def predict(self, history: History, lead: int) -> np.ndarray:
        return self.project(history.values[-1], self.fit(history), lead, history.variable)
