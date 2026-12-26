"""Public v1 payloads. TypedDict keeps service data as ordinary Python values."""

from datetime import date
from typing import Literal, NotRequired, TypedDict


class Health(TypedDict):
    status: Literal["ok"]


class Dataset(TypedDict):
    dataset_id: str
    variable: str


class UploadReceipt(TypedDict):
    upload_id: str
    dataset_id: str
    original_filename: str
    filename: str
    status: Literal["queued"]


class UploadStatus(TypedDict):
    upload_id: str
    dataset_id: str
    status: Literal["queued", "processing", "published", "failed"]
    reason: str | None


class Run(TypedDict):
    forecast_id: str
    provider: Literal["copernicus", "algorithm", "model"]
    method: str


class ForecastSeries(Dataset, Run):
    times: list[str]
    versions: dict[str, str]


class Metadata(Dataset):
    version: str
    units: str
    times: list[str]
    selected_time: str
    depths_m: list[float]
    width: int
    height: int
    longitude_edges: NotRequired[list[float]]
    latitude_edges: NotRequired[list[float]]
    available_factors: list[int]
    block_size: int
    crs: str
    dtype: str
    byte_order: str
    nodata: str
    row_order: str
    col_order: str
    grid_id: str


class SourceMetadata(Metadata):
    data_type: Literal["source"]


class ForecastMetadata(Metadata, Run):
    data_type: Literal["forecast"]
    available_at: str
    layer_available_at: list[str | None]


class Block(TypedDict):
    block_row: int
    block_col: int
    source_row_start: int
    source_col_start: int
    source_width: int
    source_height: int
    width: int
    height: int
    bbox: list[float]
    url: str


class Manifest(Dataset):
    forecast_id: NotRequired[str]
    version: str
    time: str
    depth_index: int
    depth_m: float
    factor: int
    scale_factor: int
    aggregation: Literal["native", "area_weighted_mean"]
    blocks: list[Block]


class ComparisonRow(TypedDict):
    time: str
    version: str
    available_at: str | None
    units: str
    prediction: float | None
    reference: float | None
    error: float | None
    on_time: bool


class Scores(TypedDict):
    start: str
    units: str | None
    count: int
    mae: float | None
    rmse: float | None


class Comparison(Dataset, Run, Scores):
    rows: list[ComparisonRow]
    daily: dict[str, Scores]


class Point(TypedDict):
    center: list[float]
    bbox: list[float]
    factor: int


class History(TypedDict):
    dates: list[date]
    values: list[float | None]


class Baseline(TypedDict):
    date: date
    value: float | None


class ForecastLine(Run):
    values: list[float | None]


class Forecast(TypedDict):
    dates: list[date]
    series: list[ForecastLine]


class TimeSeries(Dataset):
    depth_m: float
    units: str | None
    cell: Point
    history: History
    source_after: History
    baseline: Baseline
    forecast_history: Forecast
    forecast: Forecast
    comparison: NotRequired[Comparison]


class ToolCall(TypedDict):
    call_id: str
    duration_ms: float
    summary: str
    name: str
    arguments: dict
    ok: bool


class AssistantReply(TypedDict):
    reply: str
    model: str
    session_id: str
    tool_calls: list[ToolCall]
    usage: NotRequired[dict | None]
    blocked: NotRequired[bool]
