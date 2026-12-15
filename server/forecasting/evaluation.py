"""Offline skill evaluation. Never part of a production forecast run."""

from dataclasses import dataclass
from math import sqrt

import numpy as np


@dataclass
class Score:
    squared: float = 0.0
    absolute: float = 0.0
    bias: float = 0.0
    weight: float = 0.0
    count: int = 0

    def add(self, prediction, reference, weights):
        valid = np.isfinite(prediction) & np.isfinite(reference)
        weight = np.where(valid, weights, 0.0)
        error = np.where(valid, prediction.astype(np.float64) - reference, 0.)
        self.squared += float((weight * error**2).sum())
        self.absolute += float((weight * np.abs(error)).sum())
        self.bias += float((weight * error).sum())
        self.weight += float(weight.sum())
        self.count += int(valid.sum())

    def metrics(self):
        if not self.weight:
            return dict(rmse=None, mae=None, bias=None, n=0, weight=0.)
        return dict(rmse=sqrt(self.squared / self.weight), mae=self.absolute / self.weight,
                    bias=self.bias / self.weight, n=self.count, weight=self.weight)
