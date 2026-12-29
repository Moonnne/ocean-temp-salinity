"""只读数据工具：把已发布的温盐服务包装成模型可调用的 JSON 函数。

工具是显式白名单：只读取已发布数据，不触达上传、同步、发布、调度、配置或进程管理。
"""

import json
import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import AfterValidator, Field, FiniteFloat, TypeAdapter, ValidationError

from server.assistant.attachments import ALIASES, REGIONS, Lat, Lon, PlaybackRate
from server.datasets import forecast_catalog, service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.forecast_storage import PROVIDERS
from server.datasets.timeseries import daily_stamp, point_series

MAX_SERIES = 10
MAX_TIMES = 20
MAX_CHARS = 6000

PROVIDER_LABELS = tuple(dict.fromkeys(PROVIDERS.values()))
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
TIME = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:\d{2})?)?$")


class InvalidArgument(ValueError):
    """Validated public messages only. Never forward storage exceptions."""


def _choices(label, values):
    def validate(value):
        if value not in values:
            raise ValueError(f"Unknown {label}")
        return value

    return Annotated[str, AfterValidator(validate), Field(json_schema_extra={"enum": list(values)})]


DatasetId = _choices("dataset", FIELD_TYPES)
Provider = _choices("provider", PROVIDER_LABELS)


class NoArguments(TypedDict):
    pass


class MetadataArguments(TypedDict):
    dataset_id: DatasetId
    time: NotRequired[str]
    forecast_id: NotRequired[Identifier]


class ForecastArguments(TypedDict, total=False):
    dataset_id: DatasetId
    provider: Provider
    method: Identifier


class ViewArguments(TypedDict, total=False):
    view: Literal["globe", "flat"]
    provider: Provider
    dataset_id: DatasetId
    contours: bool
    names: bool
    lines: bool
    playing: bool
    loop: bool
    speed: PlaybackRate
    longitude: Lon
    latitude: Lat


def set_map_view(arguments):
    """Return a declarative display request. The browser owns the actual map."""
    if not arguments:
        raise InvalidArgument("请指定地图操作。")
    if ("longitude" in arguments) != ("latitude" in arguments):
        raise InvalidArgument("图钉需要完整的经纬度。")
    if "longitude" in arguments and arguments.get("view") == "globe":
        raise InvalidArgument("请在二维地图放置图钉。")
    return arguments


class RegionArguments(TypedDict):
    region_id: Annotated[str, Field(min_length=1, max_length=80)]
    show_on_map: NotRequired[bool]


def region_info(arguments):
    key = ALIASES.get(arguments["region_id"].strip().casefold())
    if not key:
        raise InvalidArgument("未找到这个海域，请核对地名或询问经纬度。")
    return dict(region_id=key, samples=REGIONS[key])


class PointArguments(TypedDict):
    card: NotRequired[Literal["none", "series", "statistics"]]
    show_on_map: NotRequired[bool]
    start_offset: NotRequired[Annotated[int, Field(ge=-7, le=7)]]
    end_offset: NotRequired[Annotated[int, Field(ge=-7, le=7)]]
    dataset_id: DatasetId
    base_date: NotRequired[str]
    longitude: FiniteFloat
    latitude: FiniteFloat
    depth_m: NotRequired[FiniteFloat]
    forecast_id: NotRequired[Identifier]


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
    grid = forecast_catalog.select_grid(arguments["dataset_id"], _time(arguments),
                                        arguments.get("forecast_id"))
    metadata = grid.metadata(include_grid=False)
    keys = ("dataset_id", "variable", "data_type", "version", "units", "width", "height",
            "selected_time", "depths_m", "forecast_id", "provider", "method", "available_at", "layer_available_at")
    return dict({key: metadata[key] for key in keys if key in metadata},
                times=metadata["times"][-MAX_TIMES:])


def list_forecast_series(arguments):
    entries = forecast_catalog.list_series(arguments.get("dataset_id"), arguments.get("provider"),
                                          arguments.get("method"))
    keys = ("forecast_id", "dataset_id", "provider", "method")
    return [dict({key: entry[key] for key in keys if key in entry},
                 times=entry.get("times", [])[-MAX_TIMES:])
            for entry in entries[:MAX_SERIES]]


def point_series_at(arguments, *, versions=None):
    if arguments.get("start_offset", -7) > arguments.get("end_offset", 7):
        raise InvalidArgument("起始日不能晚于结束日。")
    dataset_id = arguments["dataset_id"]
    longitude, latitude = arguments["longitude"], arguments["latitude"]
    depth = arguments.get("depth_m")
    _, latitudes = service.grid_edges()
    if not -180 <= longitude <= 180 or not latitudes[0] < latitude <= latitudes[-1] or (depth is not None and depth < 0):
        raise InvalidArgument("Longitude, latitude or depth is outside the grid.")
    raw = arguments.get("base_date")
    if raw is None or depth is None:
        # Resolve both defaults locally, using the exact source day for the surface layer.
        grid = service.current_grid(dataset_id)
        latest = grid.selected_time[:10]
        if raw is None:
            raw = latest
        if depth is None:
            if arguments.get("forecast_id"):
                entry = forecast_catalog.resolve(dataset_id, arguments["forecast_id"])
                stamp = daily_stamp([t for t in entry.files if t[:10] == raw])
                if not stamp:
                    raise InvalidArgument("No published forecast layer for this date.")
                grid = entry.grid(stamp)
            elif raw != latest:
                stamp = daily_stamp([t for t in grid.available_times if t[:10] == raw])
                if not stamp:
                    raise InvalidArgument("No published surface layer for this date.")
                grid = service.current_grid(dataset_id, stamp)
            depth = float(min(grid.depths))
    try:
        base = date.fromisoformat(raw)
    except (ValueError, TypeError):
        raise InvalidArgument("Invalid base_date: use YYYY-MM-DD.") from None
    if base.isoformat() != raw:
        raise InvalidArgument("Invalid base_date: use YYYY-MM-DD.")
    result = jsonable(point_series(dataset_id, base, longitude, latitude, depth,
                                   arguments.get("forecast_id"), versions=versions))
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


class Tool:
    """One definition for execution, validation and the model-facing schema."""

    def __init__(self, arguments, handler):
        self.handler = handler
        self.adapter = TypeAdapter(arguments)
        self.schema = self.adapter.json_schema()
        self.schema.pop("title", None)
        self.schema["additionalProperties"] = False
        for field in self.schema["properties"].values():
            field.pop("title", None)


REGISTRY = {
    "set_map_view": Tool(ViewArguments, set_map_view),
    "region_info": Tool(RegionArguments, region_info),
    "list_datasets": Tool(NoArguments, list_datasets),
    "dataset_metadata": Tool(MetadataArguments, dataset_metadata),
    "list_forecast_series": Tool(ForecastArguments, list_forecast_series),
    "point_timeseries": Tool(PointArguments, point_series_at),
}


def _invalid(exc, arguments):
    issue = exc.errors(include_input=False, include_url=False)[0]
    key = issue["loc"][0] if issue["loc"] else "arguments"
    if issue["type"] == "extra_forbidden":
        return f"Unsupported argument: {key}"
    if issue["type"] == "missing":
        return f"Missing argument: {key}"
    if issue["type"] == "value_error" and key in ("dataset_id", "provider"):
        return f"Unknown {key.removesuffix('_id')}: {arguments[key]!r}"
    return f"Invalid {key}."


def call(name, arguments, *, versions=None):
    """Validate before accessing data and keep storage errors out of tool output."""
    tool = REGISTRY.get(name)
    if tool is None:
        return {"error": f"Unknown tool: {name}"}
    if not isinstance(arguments, dict):
        return {"error": "Arguments must be a JSON object."}
    try:
        parsed = tool.adapter.validate_python(arguments, strict=True, extra="forbid")
    except ValidationError as exc:
        return {"error": _invalid(exc, arguments)}
    try:
        if versions is not None and name == "point_timeseries":
            return tool.handler(parsed, versions=versions)
        return tool.handler(parsed)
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
