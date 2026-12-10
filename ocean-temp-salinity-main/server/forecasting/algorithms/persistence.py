"""持续性基线：把最新一个观测场原样重复到未来各时效。"""

import numpy as np

from server.forecasting.contract import FieldHistory, Forecast, OceanForecastModel


class Persistence(OceanForecastModel):
    """S(t+h) = S(t)，所有其他模型必须对照的基准。"""

    name = "persistence"
    params: dict = {}

    def predict(self, history: FieldHistory, horizon: int = 3) -> Forecast:
        self._check(history, horizon)
        last = np.array(history.values[-1], dtype="float32", copy=True)
        # NaN 代表陆地或缺测，这里原样复制，不做任何填补
        values = np.repeat(last[None], horizon, axis=0)
        return Forecast(values, np.arange(1, horizon + 1), history.init_time,
                        history.variable, history.units, self.name, dict(self.params),
                        np.zeros(last.shape, dtype=bool))
