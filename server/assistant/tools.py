"""只读数据工具：把已发布的温盐服务包装成模型可调用的 JSON 函数。

工具是显式白名单：只读取已发布数据，不触达上传、同步、发布、调度、配置或进程管理。
"""

import json
import re
from datetime import date, datetime

from server.datasets import forecast_catalog, service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import PROVIDERS
from server.datasets.timeseries import point_series

MAX_BATCHES = 10
MAX_TIMES = 20
MAX_CHARS = 6000

PROVIDER_LABELS = tuple(dict.fromkeys(PROVIDERS.values()))
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
TIME = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?(Z|[+-]\d{2}:\d{2})?$")

ALLOWED = {
    "list_datasets": frozenset(),
    "dataset_metadata": frozenset({"dataset_id", "time", "forecast_id"}),
    "list_forecast_batches": frozenset({"dataset_id", "provider", "method", "batch_date"}),
    "point_timeseries": frozenset({"dataset_id", "base_date", "longitude", "latitude", "depth_m",
                                   "forecast_id"}),
}


def _dataset_id(arguments):
    dataset_id = arguments.get("dataset_id")
    if dataset_id not in FIELD_TYPES:
        raise ValueError(f"Unknown dataset: {dataset_id!r}")
    return dataset_id


def _name(arguments, key):
    """Opaque identifiers must stay single path-free tokens."""
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f"Invalid {key}: only letters, digits, dot, dash and underscore are allowed.")
    return value


def _time(arguments):
    value = arguments.get("time")
    if value is None:
        return None
    if not isinstance(value, str) or not TIME.fullmatch(value):
        raise ValueError("Invalid time: use an ISO UTC timestamp.")
    return value


def _provider(arguments):
    value = arguments.get("provider")
    if value is None:
        return None
    if value not in PROVIDER_LABELS:
        raise ValueError(f"Unknown provider: {value!r}")
    return value


def jsonable(value):
    """Dates and tuples in service payloads are not JSON serialisable on their own."""
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def list_datasets(_arguments):
    return service.dataset_entries()


def dataset_metadata(arguments):
    grid = forecast_catalog.select_grid(_dataset_id(arguments), _time(arguments),
                                        _name(arguments, "forecast_id"))
    metadata = grid.metadata(include_grid=False)
    keys = ("dataset_id", "variable", "data_type", "version", "units", "width", "height",
            "selected_time", "depths_m", "forecast_id", "provider", "method", "batch_date", "run_time")
    return dict({key: metadata[key] for key in keys if key in metadata},
                times=metadata["times"][-MAX_TIMES:])


def list_forecast_batches(arguments):
    if "dataset_id" in arguments:
        _dataset_id(arguments)
    batch_date = arguments.get("batch_date")
    batches = forecast_catalog.list_batches(arguments.get("dataset_id"), _provider(arguments),
                                            _name(arguments, "method"),
                                            date.fromisoformat(batch_date) if batch_date else None)
    keys = ("forecast_id", "dataset_id", "provider", "method", "batch_date", "run_time")
    return [dict({key: batch[key] for key in keys}, times=batch["times"][-MAX_TIMES:])
            for batch in batches[:MAX_BATCHES]]


def point_series_at(arguments):
    dataset_id = _dataset_id(arguments)
    longitude, latitude = float(arguments["longitude"]), float(arguments["latitude"])
    depth = float(arguments["depth_m"])
    if not -180 <= longitude <= 180 or not -90 <= latitude <= 90 or depth < 0:
        raise ValueError("Longitude, latitude or depth is outside the grid.")
    return jsonable(point_series(dataset_id, date.fromisoformat(arguments["base_date"]), longitude,
                                 latitude, depth, _name(arguments, "forecast_id")))


HANDLERS = {
    "list_datasets": list_datasets,
    "dataset_metadata": dataset_metadata,
    "list_forecast_batches": list_forecast_batches,
    "point_timeseries": point_series_at,
}

DATASET_ID = {"type": "string", "enum": list(FIELD_TYPES), "description": "数据集 ID"}

SPECS = [
    {"type": "function", "function": {
        "name": "list_datasets", "description": "列出平台注册的温盐数据集 ID 及对应的 NetCDF 变量名。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "dataset_metadata", "description": "读取一个已发布数据集的元数据：可用的 UTC 时次、原生深度层、"
            "单位、网格尺寸，以及预报批次的来源与方法。",
        "parameters": {"type": "object", "properties": {
            "dataset_id": DATASET_ID,
            "time": {"type": "string", "description": "可选，目标 UTC 时次，例如 2026-12-20T00:00:00Z"},
            "forecast_id": {"type": "string", "description": "可选，预报批次 ID，省略时使用源场"}},
            "required": ["dataset_id"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "list_forecast_batches", "description": "列出已发布且在有效期内的预报批次，按批次日期降序。",
        "parameters": {"type": "object", "properties": {
            "dataset_id": DATASET_ID,
            "provider": {"type": "string", "enum": list(PROVIDER_LABELS),
                         "description": "可选，预报来源"},
            "method": {"type": "string", "description": "可选，方法名，例如 operational 或算法注册名"},
            "batch_date": {"type": "string", "description": "可选，UTC 批次日期，格式 YYYY-MM-DD"}},
            "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "point_timeseries", "description": "读取一个原生格点的数值：基准日前七天历史、基准日值、"
            "基准日后七天各来源预报；指定 forecast_id 时附带该批次与源场的误差。",
        "parameters": {"type": "object", "properties": {
            "dataset_id": DATASET_ID,
            "base_date": {"type": "string", "description": "基准 UTC 日期，格式 YYYY-MM-DD"},
            "longitude": {"type": "number", "description": "经度，-180 到 180，东经为正"},
            "latitude": {"type": "number", "description": "纬度，-90 到 90，北纬为正"},
            "depth_m": {"type": "number", "description": "原生深度层的实际深度，单位米"},
            "forecast_id": {"type": "string", "description": "可选，用于附加误差统计的预报批次 ID"}},
            "required": ["dataset_id", "base_date", "longitude", "latitude", "depth_m"],
            "additionalProperties": False}}},
]


def specs():
    return SPECS


def call(name, arguments):
    """Return a JSON-safe payload; tool failures are reported to the model, not raised."""
    handler = HANDLERS.get(name)
    if handler is None:
        return {"error": f"Unknown tool: {name}"}
    if not isinstance(arguments, dict):
        return {"error": "Arguments must be a JSON object."}
    unsupported = sorted(set(arguments) - ALLOWED[name])
    if unsupported:
        return {"error": f"Unsupported argument: {unsupported[0]}"}
    try:
        return handler(arguments)
    except forecast_catalog.UnknownBatch:
        return {"error": "Forecast batch unavailable. Refresh the forecast list."}
    except service.SourceChanged:
        return {"error": "Data changed. Retry the request."}
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
        return {"error": str(exc) or exc.__class__.__name__}


def content(result):
    text = json.dumps(result, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "…(truncated)"
