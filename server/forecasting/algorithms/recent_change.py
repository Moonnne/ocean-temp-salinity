"""Short-lived correction from the latest available daily rate."""

import numpy as np

from server.forecasting.algorithms.spatial import RADIUS, masked_mean
from server.forecasting.contract import Algorithm, History


def recent_change(history: History):
    base = history.values[-1]
    if len(history.days) < 2:
        return np.zeros_like(base)
    delta = (base - history.values[-2]) / float(-history.days[-2])
    return masked_mean(delta, np.isfinite(delta), history.cyclic)


RECENT_CHANGE = Algorithm("recent_change", 4, RADIUS, recent_change, lambda lead: 0.5 * 0.75**(lead - 1), min_samples=2)
