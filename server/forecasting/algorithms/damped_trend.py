"""Estimate a local tendency without smoothing the initial field or filling land."""

import numpy as np

from server.forecasting.algorithms.spatial import RADIUS, masked_mean
from server.forecasting.contract import Algorithm, History


def trend(history: History):
    """Fit a slope against actual day offsets. Insufficient history retains the initial value."""
    data, days = history.values, history.days
    base = data[-1]
    if len(days) < 3:
        return np.zeros_like(base)
    # Spatial tiles with an unchanged mask need only one set of regression weights.
    mask = np.isfinite(base)
    t = days.astype(np.float64)
    if all(np.array_equal(np.isfinite(row), mask) for row in data[:-1]):
        t -= t.mean()
        slope = np.einsum("i,ijk->jk", t / (t @ t), data)
        valid = mask
    else:
        valid_data = np.isfinite(data)
        t = t[:, None, None]
        n = valid_data.sum(0)
        sx = (valid_data * t).sum(0)
        denom = n * (valid_data * t**2).sum(0) - sx**2
        valid = mask & (n >= 3) & (denom > 0)
        dy = np.where(valid_data, data, 0.)
        numer = n * (dy * t).sum(0) - sx * dy.sum(0, dtype=np.float64)
        slope = np.divide(numer, denom, out=np.zeros_like(numer), where=valid)
    return masked_mean(slope, valid, history.cyclic)


DAMPED_TREND = Algorithm("damped_trend", 10, RADIUS, trend, lambda lead: 1 - 0.5**lead, min_samples=3)
