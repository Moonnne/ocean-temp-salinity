"""逐格估计日变化率并按阻尼系数外推的趋势模型。"""

import numpy as np

from server.forecasting.contract import FieldHistory, Forecast, ForecastError, OceanForecastModel


class DampedTrend(OceanForecastModel):
    """对每个格点拟合日变化率，再用 ``phi`` 逐步衰减。

    ``S(t+h) = S(t) + b * sum(phi**i for i in 1..h)``，其中 ``b`` 是最近
    ``window`` 天的普通最小二乘斜率。有效样本少于 ``min_samples`` 或斜率
    无定义的格点退回持续性，并在 ``Forecast.fallback`` 中标记。

    逐日分析场带有网格尺度噪声，``smooth_cells`` 可选地对斜率做方形邻域
    平均，且只统计海洋格点。初始场本身不做平滑，只平滑外推的增量。
    """

    name = "damped_trend"

    def __init__(self, window: int = 5, phi: float = 0.8, min_samples: int = 3,
                 smooth_cells: int = 0):
        if window < 2:
            raise ForecastError("window must cover at least two days.")
        if not 0 < phi <= 1:
            raise ForecastError("phi must be in (0, 1].")
        if min_samples < 2 or min_samples > window:
            raise ForecastError("min_samples must be between 2 and window.")
        if smooth_cells < 0:
            raise ForecastError("smooth_cells cannot be negative.")
        self.window = window
        self.phi = phi
        self.min_samples = min_samples
        self.smooth_cells = smooth_cells
        self.params = dict(window=window, phi=phi, min_samples=min_samples,
                           smooth_cells=smooth_cells)

    @staticmethod
    def _smooth(field: np.ndarray, mask: np.ndarray, radius: int) -> np.ndarray:
        """对最后两个维度做掩膜感知的方形均值，只统计有效格点。"""
        if radius <= 0:
            return field
        size = 2 * radius + 1
        padding = ((0, 0), (radius + 1, radius), (radius + 1, radius))

        def window_sum(values: np.ndarray) -> np.ndarray:
            cumulative = np.pad(values, padding).cumsum(axis=1).cumsum(axis=2)
            return (cumulative[:, size:, size:] - cumulative[:, :-size, size:]
                    - cumulative[:, size:, :-size] + cumulative[:, :-size, :-size])

        numerator = window_sum(np.where(mask, field, 0.0))
        denominator = window_sum(np.where(mask, 1.0, 0.0))
        return np.divide(numerator, denominator, out=np.zeros_like(field),
                         where=denominator > 0)

    def predict(self, history: FieldHistory, horizon: int = 3) -> Forecast:
        self._check(history, horizon)
        length = min(self.window, len(history.times))
        if length < 2:
            raise ForecastError("at least two days are required for a trend.")
        sample = np.asarray(history.values[-length:], dtype="float64")
        days = np.arange(length, dtype="float64").reshape(length, 1, 1, 1)
        valid = np.isfinite(sample)

        # 用 float64 累计一阶矩，缺测置零并单独计数，避免污染回归
        count = valid.sum(axis=0)
        sum_t = np.where(valid, days, 0.0).sum(axis=0)
        sum_y = np.where(valid, sample, 0.0).sum(axis=0)
        sum_ty = np.where(valid, days * sample, 0.0).sum(axis=0)
        sum_tt = np.where(valid, days * days, 0.0).sum(axis=0)

        # 方差为零（常数序列）或有效样本不足时，斜率无定义，退回持续性
        denominator = count * sum_tt - sum_t * sum_t
        usable = (denominator > 1e-12) & (count >= self.min_samples)
        slope = np.divide(count * sum_ty - sum_t * sum_y, denominator,
                          out=np.zeros_like(denominator), where=usable)

        if self.smooth_cells:
            # 只平滑趋势增量；初始场保持原样，避免把边缘抹平
            slope = self._smooth(slope, usable, self.smooth_cells)
            supported = usable | (slope != 0)
        else:
            supported = usable

        base = sample[-1]
        steps = np.cumsum(self.phi ** np.arange(1, horizon + 1))
        values = base[None] + slope[None] * steps[:, None, None, None]
        values = np.where(np.isfinite(base)[None], values, np.nan)
        fallback = ~supported & np.isfinite(base)
        return Forecast(values.astype("float32"), np.arange(1, horizon + 1),
                        history.init_time, history.variable, history.units, self.name,
                        dict(self.params, window=length, slope="ols"), fallback)
