"""滚动起报回测与面积加权误差指标。"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import sqrt

import numpy as np

from server.forecasting.contract import FieldHistory, ForecastError, OceanForecastModel


def cell_edges(centers: np.ndarray) -> np.ndarray:
    """由规则网格的格点中心反推外边界。"""
    centers = np.asarray(centers, dtype="float64")
    if centers.size < 2:
        raise ForecastError("area weights need at least two cells along each axis.")
    middle = (centers[:-1] + centers[1:]) / 2
    return np.r_[2 * centers[0] - middle[0], middle, 2 * centers[-1] - middle[-1]]


def band_weights(latitude: np.ndarray, longitude: np.ndarray) -> np.ndarray:
    """球面格面积权重 ``dlambda * (sin(lat_n) - sin(lat_s))``，极区不会虚高。"""
    lat_edges = np.clip(cell_edges(latitude), -90, 90)
    lon_edges = cell_edges(longitude)
    latitude_band = np.abs(np.diff(np.sin(np.deg2rad(lat_edges))))
    longitude_band = np.abs(np.diff(np.deg2rad(lon_edges)))
    return latitude_band[:, None] * longitude_band[None, :]


def compare(prediction: np.ndarray, reference: np.ndarray,
            weights: np.ndarray) -> dict:
    """单个预测场相对参考场的面积加权误差。"""
    # 只统计预测与参考同时有效的格点，缺测不计入权重
    valid = np.isfinite(prediction) & np.isfinite(reference)
    cell_weight = np.where(valid, weights, 0.0)
    total = float(cell_weight.sum())
    if total <= 0:
        return dict(rmse=None, mae=None, bias=None, n=0, weight=0.0)
    difference = np.where(valid, prediction - reference, 0.0)
    squared = float((cell_weight * difference * difference).sum())
    absolute = float((cell_weight * np.abs(difference)).sum())
    bias = float((cell_weight * difference).sum())
    return dict(rmse=sqrt(squared / total), mae=absolute / total, bias=bias / total,
                n=int(valid.sum()), weight=total)


def skill(model_rmse: float | None, baseline_rmse: float | None) -> float | None:
    """相对基线消除的误差比例；0 表示与持续性持平，负值表示更差。"""
    if model_rmse is None or not baseline_rmse:
        return None
    return 1.0 - model_rmse / baseline_rmse


@dataclass
class Backtest:
    """按模型和时效存放的指标；时效 ``0`` 表示所有时效的汇总。"""

    metrics: dict[str, dict[int, dict]] = field(default_factory=dict)
    skill: dict[str, dict[int, float | None]] = field(default_factory=dict)
    origins: list[np.datetime64] = field(default_factory=list)
    horizon: int = 0
    fallback_cells: dict[str, int] = field(default_factory=dict)


def rolling_backtest(history: FieldHistory, models: dict[str, OceanForecastModel],
                     horizon: int | None = None, min_history: int = 3) -> Backtest:
    """在每个仍有参考日的起报点各发一次预报，模拟真实业务起报。

    模型只能看到起报点之前的数据，所以对比是真正的预报而非插值。
    """
    history.validate()
    if min_history < 2:
        raise ForecastError("min_history must cover at least two days.")
    if min_history > len(history.times):
        raise ForecastError("history is shorter than min_history.")
    weights = band_weights(history.latitude, history.longitude)
    last_origin = len(history.times) - 2
    horizon = min(horizon or (len(history.times) - 1), len(history.times) - 1)

    totals: dict[tuple[str, int], list[float]] = {}
    fallback_cells = {name: 0 for name in models}
    origins: list[np.datetime64] = []

    for origin in range(min_history - 1, last_origin + 1):
        available = min(horizon, last_origin + 1 - origin)
        if available < 1:
            break
        origins.append(history.times[origin])
        sample = FieldHistory(history.values[:origin + 1], history.times[:origin + 1],
                              history.depths_m, history.latitude, history.longitude,
                              history.variable, history.units)
        for name, model in models.items():
            forecast = model.predict(sample, available)
            if forecast.values.shape[0] != available:
                raise ForecastError(f"{name} returned the wrong number of lead days.")
            if forecast.fallback is not None:
                fallback_cells[name] += int(np.count_nonzero(forecast.fallback))
            for index in range(available):
                lead = index + 1
                result = compare(forecast.values[index], history.values[origin + lead], weights)
                # 同时累计分时效和全时效汇总，最后统一换算成 RMSE/MAE
                for key in ((name, lead), (name, 0)):
                    accumulator = totals.setdefault(key, [0.0, 0.0, 0.0, 0.0, 0.0])
                    if result["weight"] > 0:
                        squared = result["rmse"] ** 2 * result["weight"]
                        accumulator[0] += squared
                        accumulator[1] += result["mae"] * result["weight"]
                        accumulator[2] += result["bias"] * result["weight"]
                        accumulator[3] += result["weight"]
                        accumulator[4] += result["n"]

    metrics: dict[str, dict[int, dict]] = {}
    for (name, lead), (squared, absolute, bias, weight, count) in totals.items():
        if weight > 0:
            metrics.setdefault(name, {})[lead] = dict(
                rmse=sqrt(squared / weight), mae=absolute / weight,
                bias=bias / weight, n=int(count), weight=weight)
        else:
            metrics.setdefault(name, {})[lead] = dict(rmse=None, mae=None, bias=None,
                                                      n=0, weight=0.0)

    # 技能分数统一以持续性为基线，便于不同变量之间横向比较
    baseline = "persistence"
    skill_scores: dict[str, dict[int, float | None]] = {}
    for name, per_lead in metrics.items():
        for lead, result in per_lead.items():
            reference = metrics.get(baseline, {}).get(lead, {}).get("rmse")
            skill_scores.setdefault(name, {})[lead] = skill(result["rmse"], reference)

    return Backtest(metrics=metrics, skill=skill_scores, origins=origins,
                    horizon=horizon, fallback_cells=fallback_cells)
