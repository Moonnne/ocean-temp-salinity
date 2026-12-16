"""Reference forecast used by the worker and offline skill comparisons."""

import numpy as np

from server.forecasting.contract import Algorithm, History


def persist(history: History):
    return np.zeros_like(history.values[-1])


PERSISTENCE = Algorithm("persistence", 1, 0, persist, lambda lead: 0.)
