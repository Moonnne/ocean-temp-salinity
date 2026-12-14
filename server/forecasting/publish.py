"""把预测结果按平台规范发布到 ``data/forecasts/algorithm/``。

目录结构与 ``server.datasets.forecast_storage`` 一致::

    data/forecasts/algorithm/<dataset>/<method>/<UTC批次日>/<日文件>.nc

每个预报时效单独写成一天的日文件，沿用 ``server.datasets.preprocess.publish_days``
的压缩编码（zlib 一级 + shuffle）和批次属性（``available_at``、``run_time``、
``source_dataset``），点位时间序列接口据此自动读取本批次。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import mkdtemp

import numpy as np
import xarray as xr

from server.datasets.field_types import FIELD_TYPES
from server.datasets.preprocess import publish_days
from server.forecasting.algorithms.ar1 import AR1
from server.forecasting.algorithms.damped_trend import DampedTrend
from server.forecasting.algorithms.persistence import Persistence
from server.forecasting.evaluation import rolling_backtest
from server.forecasting.service import load_history

REPOSITORY = Path(__file__).resolve().parents[2]
FORECAST_ROOT = REPOSITORY / "data/forecasts"
CATEGORY = "algorithm"
# publish_days 只接受批次日 +1 至 +7 的有效日期
MAX_HORIZON = 7
DATASETS = {field.variable: field.dataset_id for field in FIELD_TYPES.values()}


def build_models(window: int = 10, phi: float = 0.5, smooth_cells: int = 8,
                 ar_window: int = 10) -> dict:
    return {
        "persistence": Persistence(),
        "damped_trend": DampedTrend(window=window, phi=phi, smooth_cells=smooth_cells),
        "ar1": AR1(window=ar_window),
    }


def dataset_for(variable: str) -> str:
    if variable not in DATASETS:
        raise ValueError(f"Unknown forecast variable {variable}. Available: {sorted(DATASETS)}")
    return DATASETS[variable]


def run_id_for(history, model_name: str) -> str:
    """批次 ID 含变量、模型、起报日期和发布时间，重复发布不会互相覆盖。"""
    init = np.datetime_as_string(history.init_time, unit="D").replace("-", "")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"fc-{history.variable}-{model_name}-{init}-{stamp}"


def batch_dir_for(dataset_id: str, method: str, batch: date, root: Path = FORECAST_ROOT) -> Path:
    return Path(root) / CATEGORY / dataset_id / method / batch.isoformat()


def _write_field(directory: Path, history, forecast, source) -> Path:
    """写成纬度升序的多时效日场文件，携带发布所需的批次属性。"""
    path = directory / "field.nc"
    values = np.asarray(forecast.values[:, :, ::-1, :], dtype="float32")
    times = forecast.init_time + np.arange(1, forecast.values.shape[0] + 1).astype("timedelta64[D]")
    dataset = xr.Dataset(
        {history.variable: (("time", "depth", "latitude", "longitude"), values)},
        coords=dict(time=times, depth=np.asarray(history.depths_m, dtype="float64"),
                    latitude=np.asarray(history.latitude[::-1], dtype="float64"),
                    longitude=np.asarray(history.longitude, dtype="float64")),
        attrs=dict(
            # publish_days 从这里读取批次属性；时区必须显式携带
            available_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            run_time=np.datetime_as_string(forecast.init_time, unit="s") + "Z",
            source_dataset=Path(source).name,
            model=forecast.model, params=json.dumps(forecast.params, ensure_ascii=False),
            init_time=str(forecast.init_time), horizon=int(forecast.values.shape[0]),
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds")))
    dataset[history.variable].attrs["units"] = history.units
    dataset.to_netcdf(path, engine="netcdf4")
    dataset.close()
    return path


def publish(source, model_name: str = "damped_trend", variable: str | None = None,
            horizon: int = 3, root: Path = FORECAST_ROOT, models: dict | None = None) -> dict:
    """回测、发布日文件并写出 ``run.json``，返回批次记录。

    输出遵循平台预测规范：``<root>/algorithm/<dataset>/<method>/<批次日>/``
    下每个时效一个日文件，批次日取历史场最后一个有效时次的 UTC 日期。
    """
    history = load_history(source, variable)
    if not isinstance(horizon, int) or not 1 <= horizon <= MAX_HORIZON:
        raise ValueError(f"horizon must be an integer between 1 and {MAX_HORIZON}.")
    candidates = models or build_models()
    if model_name not in candidates:
        raise ValueError(f"Unknown model {model_name}. Available: {sorted(candidates)}")
    backtest = rolling_backtest(history, candidates, horizon)
    if not backtest.origins:
        raise ValueError("History is too short for a rolling backtest.")

    forecast = candidates[model_name].predict(history, horizon)
    dataset_id = dataset_for(history.variable)
    init_day = np.datetime_as_string(history.init_time, unit="D")
    batch = date.fromisoformat(init_day)
    run_id = run_id_for(history, model_name)
    try:
        source_ref = Path(source).resolve().relative_to(REPOSITORY).as_posix()
    except ValueError:
        source_ref = str(Path(source).resolve())

    target_dir = batch_dir_for(dataset_id, model_name, batch, root)
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(mkdtemp(prefix=".staging-", dir=root))
    try:
        field_path = _write_field(staging, history, forecast, source)
        # 由平台预处理负责拆日、压缩、写批次属性；输入必须是完整全球网格
        published = publish_days(field_path, dataset_id, target_dir, batch=batch)
        record = dict(
            run_id=run_id, dataset_id=dataset_id, variable=history.variable,
            units=history.units, provider="algorithm", method=model_name,
            model=model_name, params=forecast.params, init_time=str(history.init_time),
            batch_date=batch.isoformat(), horizon=int(forecast.values.shape[0]),
            status="succeeded",
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            times=[np.datetime_as_string(forecast.init_time + np.timedelta64(step, "D"),
                                         unit="s") + "Z" for step in range(1, horizon + 1)],
            depths_m=[float(depth) for depth in history.depths_m],
            width=int(forecast.values.shape[3]), height=int(forecast.values.shape[2]),
            source=source_ref,
            path=target_dir.relative_to(root).as_posix(),
            files=[path.name for path in published],
            field_bytes=sum(path.stat().st_size for path in published),
            metrics={name: {str(lead): values for lead, values in per_lead.items()}
                     for name, per_lead in backtest.metrics.items()},
            skill={name: {str(lead): value for lead, value in per_lead.items()}
                   for name, per_lead in backtest.skill.items()},
            origins=len(backtest.origins),
        )
        record_path = staging / "run.json"
        record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        record_path.replace(target_dir / "run.json")
    finally:
        # 临时目录只保留输入 NC，发布完成后整体删除
        for leftover in staging.glob("*"):
            leftover.unlink(missing_ok=True)
        staging.rmdir()
    return record


def load_run(run_id: str, root: Path = FORECAST_ROOT) -> dict | None:
    """按批次 ID 查找 ``run.json``；ID 非法或文件缺失时返回 None。"""
    if not run_id or Path(run_id).name != run_id:
        return None
    for path in Path(root).glob(f"{CATEGORY}/*/*/*/run.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if record.get("run_id") == run_id:
            return record
    return None


def list_runs(root: Path = FORECAST_ROOT) -> list[dict]:
    """列出所有已发布批次的摘要，按创建时间倒序。"""
    records = []
    for path in Path(root).glob(f"{CATEGORY}/*/*/*/run.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        records.append({key: record.get(key) for key in
                        ("run_id", "dataset_id", "variable", "provider", "method",
                         "batch_date", "init_time", "horizon", "status", "created_at", "path")})
    return sorted(records, key=lambda item: item.get("created_at") or "", reverse=True)


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="生成并发布一个算法预测批次")
    parser.add_argument("--nc", required=True, help="源 NetCDF（完整全球网格）")
    parser.add_argument("--variable", help="变量名，缺省自动识别")
    parser.add_argument("--model", default="damped_trend", choices=["persistence", "damped_trend", "ar1"])
    parser.add_argument("--horizon", type=int, default=3, help="预报时效天数，1 至 7")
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
          f"{record['horizon']} 个时效，{len(record['files'])} 个日文件）")
    print("前端可通过 GET /api/v1/field/timeseries 在点位时间序列中看到该批次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
