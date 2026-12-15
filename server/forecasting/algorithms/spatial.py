"""Spatial smoothing of temporal increments only, with longitude periodicity."""

import numpy as np


RADIUS = 8


def masked_mean(field, valid, cyclic):
    """Masked box mean. Only a complete global longitude axis wraps."""
    r = RADIUS

    def box_sum(values):
        padded = np.pad(values, ((0, 0), (r, r)), mode="wrap" if cyclic else "constant")
        integral = np.pad(padded, ((r + 1, r), (1, 0))).cumsum(0, dtype=np.float64)
        integral.cumsum(1, out=integral)
        k = 2 * r + 1
        strips = integral[k:] - integral[:-k]
        return strips[:, k:] - strips[:, :-k]

    total = box_sum(np.where(valid, field, 0.0))
    count = box_sum(valid)
    return np.divide(total, count, out=np.zeros_like(total), where=valid & (count > 0))
