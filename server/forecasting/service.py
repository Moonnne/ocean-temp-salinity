"""把 NetCDF 文件读成预测模型使用的历史场契约。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import xarray as xr

from server.forecasting.contract import FieldHistory, ForecastError

COORDINATES = {
    "time": ("time", "t"),
    "depth": ("depth", "deptht", "lev", "z"),
    "latitude": ("latitude", "lat", "nav_lat", "y"),
    "longitude": ("longitude", "lon", "nav_lon", "x"),
}
VARIABLES = ("thetao", "so", "temp", "temperature", "salinity", "to")


def _pick_variable(dataset: xr.Dataset, requested: str | None) -> str:
    """确定要读取的变量：优先用调用方指定值，否则自动识别温度或盐度。"""
    names = {name.lower(): name for name in dataset.data_vars}
    if requested:
        if requested.lower() not in names:
            raise ForecastError(f"Variable {requested} is not present. Available: {sorted(names)}.")
        return names[requested.lower()]
    for candidate in VARIABLES:
        if candidate in names:
            return names[candidate]
    raise ForecastError("No temperature or salinity variable was found. Pass one explicitly.")


def _pick_coordinate(dataset: xr.Dataset, role: str) -> str:
    """按常见命名找出时间、深度、纬度或经度坐标。"""
    for candidate in COORDINATES[role]:
        if candidate in dataset.coords or candidate in dataset.variables:
            return candidate
    raise ForecastError(f"The file has no {role} coordinate.")


def _open_dataset(path: Path) -> xr.Dataset:
    return xr.open_dataset(path, engine="netcdf4", cache=False)


def load_history(path: str | Path, variable: str | None = None, bbox: tuple[float, float, float, float] | None = None,
                 depth_indices: list[int] | None = None, max_days: int | None = None) -> FieldHistory:
    """读取单个变量，返回北→南、西→东排列的逐日历史场。"""
    path = Path(path)
    if not path.is_file():
        raise ForecastError(f"File not found: {path}")
    with _open_dataset(path) as dataset:
        name = _pick_variable(dataset, variable)
        data = dataset[name]
        time_name = _pick_coordinate(dataset, "time")
        depth_name = _pick_coordinate(dataset, "depth")
        lat_name = _pick_coordinate(dataset, "latitude")
        lon_name = _pick_coordinate(dataset, "longitude")
        missing = [dim for dim in (time_name, depth_name, lat_name, lon_name) if dim not in data.dims]
        if missing:
            raise ForecastError(f"Variable {name} is missing dimensions: {missing}.")

        # 统一维度顺序为 (time, depth, latitude, longitude)
        data = data.transpose(time_name, depth_name, lat_name, lon_name)
        if bbox is not None:
            west, south, east, north = bbox
            if west >= east:
                raise ForecastError("bbox cannot cross the dateline in this reader.")
            lat = dataset[lat_name].values.astype("float64")
            lon = dataset[lon_name].values.astype("float64")
            rows = np.flatnonzero((lat >= south) & (lat <= north))
            cols = np.flatnonzero((lon >= west) & (lon <= east))
            if not rows.size or not cols.size:
                raise ForecastError("bbox does not overlap the file coordinates.")
            data = data.isel({lat_name: rows, lon_name: cols})
        if depth_indices is not None:
            data = data.isel({depth_name: list(depth_indices)})

        values = np.asarray(data.values, dtype="float32")
        times = np.asarray(data[time_name].values).astype("datetime64[s]")
        depths = np.asarray(data[depth_name].values, dtype="float64")
        latitude = np.asarray(data[lat_name].values, dtype="float64")
        longitude = np.asarray(data[lon_name].values, dtype="float64")
        units = str(data.attrs.get("units", ""))

    # 统一成纬度北→南、经度西→东，与 FieldHistory 契约和分块接口一致
    if times.ndim != 1 or np.any(np.diff(times).astype("timedelta64[s]").astype(np.int64) <= 0):
        order = np.argsort(times)
        times = times[order]
        values = values[order]
    if len(latitude) > 1 and np.diff(latitude)[0] > 0:
        latitude = latitude[::-1]
        values = values[:, :, ::-1, :]
    if len(longitude) > 1 and np.diff(longitude)[0] < 0:
        longitude = longitude[::-1]
        values = values[:, :, :, ::-1]
    if max_days is not None:
        if max_days < 2:
            raise ForecastError("max_days must cover at least two days.")
        values, times = values[-max_days:], times[-max_days:]

    history = FieldHistory(values, times, depths, latitude, longitude, name, units)
    history.validate()
    return history
