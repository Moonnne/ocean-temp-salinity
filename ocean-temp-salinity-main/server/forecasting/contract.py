"""预测模型、回测和报告共用的数据契约。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import numpy as np


class ForecastError(ValueError):
    """输入或配置有误，可安全返回给调用方。"""


@dataclass
class FieldHistory:
    """单个变量在规则经纬网格上的历史场，行方向为北到南。

    ``values`` 的形状是 ``(time, depth, latitude, longitude)``，缺测用 NaN。
    ``times`` 为逐日等间隔、由旧到新的 UTC 时间轴；纬度严格递减、经度严格递增，
    与 ``server.datasets`` 对外提供的北在前的切片方向保持一致。
    """

    values: np.ndarray
    times: np.ndarray
    depths_m: np.ndarray
    latitude: np.ndarray
    longitude: np.ndarray
    variable: str
    units: str = ""

    def validate(self) -> None:
        """校验维度、时间轴、深度和经纬度顺序，避免模型读到方向错误的数据。"""
        if self.values.ndim != 4:
            raise ForecastError("values must have time, depth, latitude and longitude dimensions.")
        expected = (len(self.times), len(self.depths_m), len(self.latitude), len(self.longitude))
        if self.values.shape != expected:
            raise ForecastError(f"values shape {self.values.shape} does not match coordinates {expected}.")
        # 预测至少需要两天历史，且时间轴必须是严格递增的逐日序列
        if len(self.times) < 2:
            raise ForecastError("At least two time steps are required for a forecast.")
        steps = np.diff(self.times).astype("timedelta64[s]").astype(np.int64)
        if np.any(steps <= 0):
            raise ForecastError("time must be strictly increasing.")
        if np.any(steps != 86400):
            raise ForecastError("time spacing must be exactly one day.")
        for name, axis in (("depth", self.depths_m), ("latitude", self.latitude),
                           ("longitude", self.longitude)):
            if axis.ndim != 1 or not np.all(np.isfinite(axis)):
                raise ForecastError(f"{name} must be a finite one-dimensional coordinate.")
        # 纬度北高南低、经度西低东高，与分块接口的行列方向一致
        if len(self.latitude) > 1 and np.any(np.diff(self.latitude) >= 0):
            raise ForecastError("latitude must be ordered north to south.")
        if len(self.longitude) > 1 and np.any(np.diff(self.longitude) <= 0):
            raise ForecastError("longitude must be ordered west to east.")

    @property
    def init_time(self) -> np.datetime64:
        return self.times[-1]

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.values.shape[1:]

    def window(self, length: int) -> "FieldHistory":
        """只保留最近 ``length`` 天，其余坐标原样保留。"""
        if length < 2 or length > len(self.times):
            raise ForecastError("window length is outside the available history.")
        return FieldHistory(self.values[-length:], self.times[-length:], self.depths_m,
                            self.latitude, self.longitude, self.variable, self.units)


@dataclass
class Forecast:
    """预测场及其发布所需的元数据。

    ``values`` 形状为 ``(lead_day, depth, latitude, longitude)``，float32，
    初始场的缺测格点保持 NaN。``fallback`` 标记模型无法拟合、退回持续性的格点。
    """

    values: np.ndarray
    lead_days: np.ndarray
    init_time: np.datetime64
    variable: str
    units: str
    model: str
    params: dict = field(default_factory=dict)
    fallback: np.ndarray | None = None


class OceanForecastModel(ABC):
    """确定性的 CPU 预测模型：输入历史场，输出未来场。"""

    name = "model"

    @abstractmethod
    def predict(self, history: FieldHistory, horizon: int = 3) -> Forecast:
        """返回 ``init_time`` 之后连续 ``horizon`` 天的预测场。"""
        raise NotImplementedError

    def describe(self) -> dict:
        return dict(model=self.name, **getattr(self, "params", {}))

    def _check(self, history: FieldHistory, horizon: int) -> None:
        history.validate()
        if not isinstance(horizon, int) or horizon < 1:
            raise ForecastError("horizon must be a positive integer.")
