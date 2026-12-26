"""只读数据工具：把已发布的温盐服务包装成模型可调用的 JSON 函数。

工具是显式白名单：只读取已发布数据，不触达上传、同步、发布、调度、配置或进程管理。
"""

import json
import re
from datetime import UTC, date, datetime
from math import isfinite

from server.datasets import forecast_catalog, service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import PROVIDERS
from server.datasets.timeseries import point_series

MAX_SERIES = 10
MAX_TIMES = 20
MAX_CHARS = 6000

PROVIDER_LABELS = tuple(dict.fromkeys(PROVIDERS.values()))
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
TIME = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:\d{2})?)?$")


class InvalidArgument(ValueError):
    """Validated public messages only. Never forward storage exceptions."""


def _dataset_id(arguments):
    dataset_id = arguments.get("dataset_id")
    if not isinstance(dataset_id, str) or dataset_id not in FIELD_TYPES:
        raise InvalidArgument(f"Unknown dataset: {dataset_id!r}")
    return dataset_id


def _name(arguments, key):
    """Opaque identifiers must stay single path-free tokens."""
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise InvalidArgument(f"Invalid {key}: only letters, digits, dot, dash and underscore are allowed.")
    return value


def _time(arguments):
    value = arguments.get("time")
    if value is None:
        return None
    if not isinstance(value, str) or not TIME.fullmatch(value):
        raise InvalidArgument("Invalid time: use an ISO UTC timestamp.")
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(UTC)
    except (ValueError, OverflowError):
        raise InvalidArgument("Invalid time: use an ISO UTC timestamp.") from None
    return stamp.replace(tzinfo=None).isoformat(timespec="seconds") + "Z"


def _provider(arguments):
    value = arguments.get("provider")
    if value is None:
        return None
    if value not in PROVIDER_LABELS:
        raise InvalidArgument(f"Unknown provider: {value!r}")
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
    published = {item["dataset_id"] for item in service.dataset_entries(published_only=True)}
    return [dict(item, published=item["dataset_id"] in published) for item in service.dataset_entries()]


def dataset_metadata(arguments):
    grid = forecast_catalog.select_grid(_dataset_id(arguments), _time(arguments),
                                        _name(arguments, "forecast_id"))
    metadata = grid.metadata(include_grid=False)
    keys = ("dataset_id", "variable", "data_type", "version", "units", "width", "height",
            "selected_time", "depths_m", "forecast_id", "provider", "method", "available_at", "layer_available_at")
    return dict({key: metadata[key] for key in keys if key in metadata},
                times=metadata["times"][-MAX_TIMES:])


def list_forecast_series(arguments):
    if "dataset_id" in arguments:
        _dataset_id(arguments)
    entries = forecast_catalog.list_series(arguments.get("dataset_id"), _provider(arguments),
                                          _name(arguments, "method"))
    keys = ("forecast_id", "dataset_id", "provider", "method")
    return [dict({key: entry[key] for key in keys if key in entry},
                 times=entry.get("times", [])[-MAX_TIMES:])
            for entry in entries[:MAX_SERIES]]


def point_series_at(arguments):
    dataset_id = _dataset_id(arguments)
    longitude, latitude = float(arguments["longitude"]), float(arguments["latitude"])
    depth = float(arguments["depth_m"])
    _, latitudes = service.grid_edges()
    if not -180 <= longitude <= 180 or not latitudes[0] < latitude <= latitudes[-1] or depth < 0:
        raise InvalidArgument("Longitude, latitude or depth is outside the grid.")
    raw = arguments["base_date"]
    try:
        base = date.fromisoformat(raw)
    except (ValueError, TypeError):
        raise InvalidArgument("Invalid base_date: use YYYY-MM-DD.") from None
    if base.isoformat() != raw:
        raise InvalidArgument("Invalid base_date: use YYYY-MM-DD.")
    result = jsonable(point_series(dataset_id, base, longitude, latitude, depth,
                                   _name(arguments, "forecast_id")))
    # Keep the exact scores for the requested day. The other 14 playback windows
    # and repeated version strings can exhaust the model context before MAE/RMSE.
    if "comparison" in result:
        comparison = result["comparison"]
        comparison.pop("daily")
        comparison["rows"] = [
            {key: row[key] for key in ("time", "prediction", "reference", "error")}
            for row in comparison["rows"]
            if comparison["start"] <= row["time"][:10] <= raw and row["error"] is not None
            and row["units"] == comparison["units"]
        ]
    return result


HANDLERS = {
    "list_datasets": list_datasets,
    "dataset_metadata": dataset_metadata,
    "list_forecast_series": list_forecast_series,
    "point_timeseries": point_series_at,
}

DATASET_ID = {"type": "string", "enum": list(FIELD_TYPES)}
STRING = {"type": "string"}
NUMBER = {"type": "number"}


def _schema(properties, required=()):
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return schema


# Names, argument types and allowed values stay under server control.
PARAMETERS = {
    "list_datasets": _schema({}),
    "dataset_metadata": _schema(
        {"dataset_id": DATASET_ID, "time": STRING, "forecast_id": STRING},
        ("dataset_id",),
    ),
    "list_forecast_series": _schema({
        "dataset_id": DATASET_ID,
        "provider": {"type": "string", "enum": list(PROVIDER_LABELS)},
        "method": STRING,
    }),
    "point_timeseries": _schema(
        {"dataset_id": DATASET_ID, "base_date": STRING, "longitude": NUMBER,
         "latitude": NUMBER, "depth_m": NUMBER, "forecast_id": STRING},
        ("dataset_id", "base_date", "longitude", "latitude", "depth_m"),
    ),
}


def call(name, arguments):
    """Return a JSON-safe payload; tool failures are reported to the model, not raised."""
    handler = HANDLERS.get(name)
    if handler is None:
        return {"error": f"Unknown tool: {name}"}
    if not isinstance(arguments, dict):
        return {"error": "Arguments must be a JSON object."}
    schema = PARAMETERS[name]
    unsupported = sorted(set(arguments) - schema["properties"].keys())
    if unsupported:
        return {"error": f"Unsupported argument: {unsupported[0]}"}
    for key in schema.get("required", ()):
        if key not in arguments:
            return {"error": f"Missing argument: {key}"}
    try:
        for key, value in arguments.items():
            kind = schema["properties"][key]["type"]
            if kind == "number" and (type(value) not in (int, float) or not isfinite(value)):
                return {"error": f"Invalid {key}: expected a finite number."}
            if kind == "string" and not isinstance(value, str):
                return {"error": f"Invalid {key}: expected a string."}
        return handler(arguments)
    except InvalidArgument as exc:
        return {"error": str(exc)}
    except forecast_catalog.UnknownSeries:
        return {"error": "Forecast series unavailable. Refresh the forecast list."}
    except service.SourceChanged:
        return {"error": "Data changed. Retry the request."}
    except (FileNotFoundError, KeyError):
        return {"error": "No published data for this dataset or UTC time."}
    except (ValueError, TypeError, OverflowError):
        return {"error": "Invalid point, date, layer or dataset."}
    except (OSError, RuntimeError):
        return {"error": "Data temporarily unavailable."}


def encode_result(result):
    text = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(text) <= MAX_CHARS:
        return text, not (isinstance(result, dict) and "error" in result)
    return json.dumps({"error": "Result too large. Narrow the query.", "truncated": True}), False
