"""把预测结果发布成带版本的网格目录，供 ``/api/v1/field`` 直接读取。"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from tempfile import mkdtemp

import numpy as np
import xarray as xr

from server.datasets import service as grids
from server.forecasting.algorithms.ar1 import AR1
from server.forecasting.algorithms.damped_trend import DampedTrend
from server.forecasting.algorithms.persistence import Persistence
from server.forecasting.evaluation import rolling_backtest
from server.forecasting.service import load_history

REPOSITORY = Path(__file__).resolve().parents[2]
RUN_ROOT = REPOSITORY / "data/forecasts"


def build_models(window: int = 10, phi: float = 0.5, smooth_cells: int = 8,
                 ar_window: int = 10) -> dict:
    return {
        "persistence": Persistence(),
        "damped_trend": DampedTrend(window=window, phi=phi, smooth_cells=smooth_cells),
        "ar1": AR1(window=ar_window),
    }


def run_id_for(history, model_name: str) -> str:
    """批次 ID 含变量、模型、起报日期和发布时间，重复发布不会互相覆盖。"""
    init = np.datetime_as_string(history.init_time, unit="D").replace("-", "")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"fc-{history.variable}-{model_name}-{init}-{stamp}"


def _write_field(directory: Path, history, forecast) -> Path:
    """按源文件约定写成纬度升序的日场文件，时间轴为各预报有效时刻。"""
    path = directory / "field.nc"
    values = np.asarray(forecast.values[:, :, ::-1, :], dtype="float32")
    times = forecast.init_time + np.arange(1, forecast.values.shape[0] + 1).astype("timedelta64[D]")
    dataset = xr.Dataset(
        {history.variable: (("time", "depth", "latitude", "longitude"), values)},
        coords=dict(time=times, depth=np.asarray(history.depths_m, dtype="float64"),
                    latitude=np.asarray(history.latitude[::-1], dtype="float64"),
                    longitude=np.asarray(history.longitude, dtype="float64")),
        attrs=dict(model=forecast.model, params=json.dumps(forecast.params, ensure_ascii=False),
                   init_time=str(forecast.init_time), horizon=int(forecast.values.shape[0]),
                   created_at=datetime.now(timezone.utc).isoformat(timespec="seconds")))
    dataset[history.variable].attrs["units"] = history.units
    dataset.to_netcdf(path, engine="netcdf4")
    dataset.close()
    return path


def publish(source, model_name: str = "damped_trend", variable: str | None = None,
            horizon: int = 3, root: Path = RUN_ROOT, models: dict | None = None) -> dict:
    """回测、写出 ``field.nc`` 和 ``run.json``，并返回批次记录。"""
    history = load_history(source, variable)
    candidates = models or build_models()
    if model_name not in candidates:
        raise ValueError(f"Unknown model {model_name}. Available: {sorted(candidates)}")
    backtest = rolling_backtest(history, candidates, horizon)
    if not backtest.origins:
        raise ValueError("History is too short for a rolling backtest.")

    forecast = candidates[model_name].predict(history, horizon)
    run_id = run_id_for(history, model_name)
    try:
        source_ref = Path(source).resolve().relative_to(REPOSITORY).as_posix()
    except ValueError:
        source_ref = str(Path(source).resolve())
    # 先写临时目录，全部成功后再原子改名，失败不会留下半个批次
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(mkdtemp(prefix=".staging-", dir=root))
    try:
        field_path = _write_field(staging, history, forecast)
        record = dict(
            run_id=run_id, dataset_id=run_id, variable=history.variable, units=history.units,
            model=model_name, params=forecast.params, init_time=str(history.init_time),
            horizon=int(forecast.values.shape[0]), status="succeeded",
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            times=[np.datetime_as_string(forecast.init_time + np.timedelta64(step, "D"),
                                         unit="s") + "Z" for step in range(1, horizon + 1)],
            depths_m=[float(depth) for depth in history.depths_m],
            width=int(forecast.values.shape[3]), height=int(forecast.values.shape[2]),
            source=source_ref, path=f"{run_id}/{field_path.name}",
            field_bytes=int(field_path.stat().st_size),
            metrics={name: {str(lead): values for lead, values in per_lead.items()}
                     for name, per_lead in backtest.metrics.items()},
            skill={name: {str(lead): value for lead, value in per_lead.items()}
                   for name, per_lead in backtest.skill.items()},
            origins=len(backtest.origins),
        )
        (staging / "run.json").write_text(json.dumps(record, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
        target = root / run_id
        if target.exists():
            shutil.rmtree(target)
        staging.replace(target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return record


def load_run(run_id: str, root: Path = RUN_ROOT) -> dict | None:
    """读取一个批次的 run.json；ID 非法或文件缺失时返回 None。"""
    if not run_id or Path(run_id).name != run_id:
        return None
    path = root / run_id / "run.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def list_runs(root: Path = RUN_ROOT) -> list[dict]:
    """列出所有已发布批次的摘要，按创建时间倒序。"""
    if not root.is_dir():
        return []
    records = []
    for path in root.glob("*/run.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        records.append({key: record.get(key) for key in
                        ("run_id", "dataset_id", "variable", "model", "init_time",
                         "horizon", "status", "created_at")})
    return sorted(records, key=lambda item: item.get("created_at") or "", reverse=True)


@lru_cache(maxsize=8)
def _grid(run_id: str, root: Path) -> grids.Grid | None:
    """按批次记录构造可服务网格，结果按进程缓存避免重复打开 NC。"""
    record = load_run(run_id, root)
    if record is None:
        return None
    path = root / record["path"]
    if not path.is_file():
        raise OSError(f"Forecast field is missing: {path}")
    return grids.grid_from_file(path, run_id, record["variable"], run_id, factors=(1,))


def grid_for_run(run_id: str, root: Path = RUN_ROOT) -> grids.Grid | None:
    """对外的批次取网格入口；未知批次返回 None。"""
    return _grid(run_id, root)


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="生成并发布一个预测批次")
    parser.add_argument("--nc", required=True, help="源 NetCDF")
    parser.add_argument("--variable", help="变量名，缺省自动识别")
    parser.add_argument("--model", default="damped_trend", choices=["persistence", "damped_trend", "ar1"])
    parser.add_argument("--horizon", type=int, default=3)
    parser.add_argument("--window", type=int, default=10)
    parser.add_argument("--phi", type=float, default=0.5)
    parser.add_argument("--smooth", type=int, default=8)
    parser.add_argument("--register", action="store_true", help="同时写入 PostgreSQL 的 forecast_runs")
    arguments = parser.parse_args(argv)

    record = publish(arguments.nc, arguments.model, arguments.variable, arguments.horizon,
                     models=build_models(arguments.window, arguments.phi, arguments.smooth))
    if arguments.register:
        from server.forecasting.repository import register_run

        register_run(record)
        print("已登记到 PostgreSQL 的 forecast_runs")
    print(f"已发布 {record['run_id']}：{record['path']}（{record['width']}×{record['height']}，"
          f"{record['horizon']} 个时效）")
    print(f"元数据：GET /api/v1/datasets/{record['run_id']}/metadata")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
