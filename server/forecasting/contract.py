"""Numerical contract shared by the worker and offline evaluation."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np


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

    def project(self, base, delta, lead):
        if not 1 <= lead <= 7:
            raise ValueError("Expected a lead of 1 to 7 days")
        result = np.asarray(base + self.multiplier(lead) * delta, dtype=base.dtype)
        if result.shape != base.shape or not np.array_equal(np.isfinite(result), np.isfinite(base)):
            raise ValueError("Prediction changed the source grid or mask")
        return result

    def predict(self, history: History, lead: int) -> np.ndarray:
        return self.project(history.values[-1], self.fit(history), lead)
