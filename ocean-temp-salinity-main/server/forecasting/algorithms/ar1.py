"""逐格一阶自回归 AR(1) 模型，用最近窗口拟合后向前迭代。"""

import numpy as np

from server.forecasting.contract import FieldHistory, Forecast, ForecastError, OceanForecastModel


class AR1(OceanForecastModel):
    """逐格拟合 ``S(t+1) = a * S(t) + c``，再迭代到未来各时效。

    系数被限制在 ``[0, max_coefficient]``，防止噪声窗口导致外推发散。
    拟合无定义的格点保留最后一个观测值，等价于持续性基线。
    """

    name = "ar1"

    def __init__(self, window: int = 7, min_samples: int = 4, max_coefficient: float = 0.999):
        if window < 3:
            raise ForecastError("window must cover at least three days.")
        if not 2 <= min_samples <= window - 1:
            raise ForecastError("min_samples must leave room for at least one pair.")
        if not 0 < max_coefficient <= 0.999:
            raise ForecastError("max_coefficient must be in (0, 0.999].")
        self.window = window
        self.min_samples = min_samples
        self.max_coefficient = max_coefficient
        self.params = dict(window=window, min_samples=min_samples,
                           max_coefficient=max_coefficient)

    def predict(self, history: FieldHistory, horizon: int = 3) -> Forecast:
        self._check(history, horizon)
        length = min(self.window, len(history.times))
        if length < 2:
            raise ForecastError("at least two days are required for an AR(1) fit.")
        sample = np.asarray(history.values[-length:], dtype="float64")
        # 相邻两天组成 (S(t), S(t+1)) 样本对，任一端缺测则丢弃该对
        previous, following = sample[:-1], sample[1:]
        valid = np.isfinite(previous) & np.isfinite(following)

        count = valid.sum(axis=0)
        sum_x = np.where(valid, previous, 0.0).sum(axis=0)
        sum_y = np.where(valid, following, 0.0).sum(axis=0)
        sum_xx = np.where(valid, previous * previous, 0.0).sum(axis=0)
        sum_xy = np.where(valid, previous * following, 0.0).sum(axis=0)

        denominator = count * sum_xx - sum_x * sum_x
        scale = np.maximum(count * sum_xx, 1e-12)
        usable = (denominator > 1e-10 * scale) & (count >= self.min_samples)
        coefficient = np.divide(count * sum_xy - sum_x * sum_y, denominator,
                                out=np.zeros_like(denominator), where=usable)
        coefficient = np.clip(coefficient, 0.0, self.max_coefficient)
        intercept = np.divide(sum_y - coefficient * sum_x,
                              np.maximum(count, 1), out=np.zeros_like(sum_y), where=count > 0)
        # 拟合无定义的格点改用 a=1、c=0，即保持最后一个观测值不变
        coefficient = np.where(usable, coefficient, 1.0)
        intercept = np.where(usable, intercept, 0.0)

        base = sample[-1]
        current = base
        output = np.empty((horizon,) + base.shape, dtype="float64")
        for step in range(horizon):
            current = coefficient * current + intercept
            output[step] = current
        output = np.where(np.isfinite(base)[None], output, np.nan)
        fallback = ~usable & np.isfinite(base)
        return Forecast(output.astype("float32"), np.arange(1, horizon + 1),
                        history.init_time, history.variable, history.units, self.name,
                        dict(self.params, window=length), fallback)
