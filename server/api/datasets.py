import asyncio
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Annotated
from urllib.parse import urlencode
from uuid import uuid4

from starlette.requests import ClientDisconnect
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from server.api.responses import ApiResponse, success
from server.datasets import forecast_catalog, service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.field_types.base import FieldType
from server.datasets.preprocess import validate_upload
from server.datasets.timeseries import point_series

router = APIRouter(tags=["Datasets"])


class NetCDFFormParser(MultiPartParser):
    """Stream the single file part into the request's downloading/ file."""

    def __init__(self, headers, stream, output):
        super().__init__(headers, stream, max_files=1, max_fields=2)
        self.output = output
        self.complete = False

    def on_part_data(self, data, start, end):
        if self._current_part.file is None:
            super().on_part_data(data, start, end)
        else:
            self.output.write(memoryview(data)[start:end])

    def on_end(self):
        self.complete = True


async def upload_chunks(request):
    received = 0
    stream = request.stream()
    while True:
        try:
            chunk = await asyncio.wait_for(anext(stream), timeout=60)
        except StopAsyncIteration:
            break
        received += len(chunk)
        yield chunk
    length = request.headers.get("content-length")
    if length and int(length) != received:
        raise HTTPException(400, "Incomplete upload.")


@router.post("/datasets/uploads", status_code=202,
            openapi_extra={"requestBody": {"required": True, "content": {
                "multipart/form-data": {"schema": {"type": "object",
                    "required": ["dataset_id", "file"], "properties": {
                        "dataset_id": {"type": "string", "enum": list(FIELD_TYPES)},
                        "filename": {"type": "string"},
                        "file": {"type": "string", "format": "binary"}}}}}}})
async def upload(request: Request) -> ApiResponse[dict]:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "Expected multipart/form-data.")
    token = uuid4().hex
    staging = service.DATA / "downloading" / f"{token}.part"
    staging.parent.mkdir(parents=True, exist_ok=True)
    try:
        with staging.open("xb") as output:
            parser = NetCDFFormParser(request.headers, upload_chunks(request), output)
            form = await parser.parse()
            try:
                if not parser.complete:
                    raise HTTPException(400, "Incomplete multipart upload.")
                dataset_id, file = form.get("dataset_id"), form.get("file")
                if not isinstance(dataset_id, str) or not isinstance(file, UploadFile):
                    raise HTTPException(422, "Expected dataset_id and file form fields.")
                filename = form.get("filename") or file.filename
                if not isinstance(filename, str):
                    raise HTTPException(422, "Expected a text filename.")
                if dataset_id not in FIELD_TYPES:
                    raise HTTPException(404, "Unknown dataset.")
                if not output.tell():
                    raise HTTPException(400, "Empty file.")
            finally:
                await form.close()
        try:
            validation = asyncio.create_task(asyncio.to_thread(validate_upload, staging, dataset_id))
            try:
                await asyncio.shield(validation)
            except asyncio.CancelledError:
                await validation  # Release the NetCDF file handle before unlinking on Windows.
                raise
        except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
            raise HTTPException(422, f"Invalid NetCDF: {exc}") from None
        if await request.is_disconnected():
            raise ClientDisconnect
        raw = service.RAW / dataset_id / f"{token}.nc"
        raw.parent.mkdir(parents=True, exist_ok=True)
        staging.replace(raw)
        return success(dict(dataset_id=dataset_id, filename=raw.name, original_filename=filename, status="queued"))
    except MultiPartException as exc:
        raise HTTPException(400, exc.message) from None
    except TimeoutError:
        raise HTTPException(408, "Upload inactivity timeout.") from None
    except ClientDisconnect:
        raise HTTPException(400, "Upload disconnected.") from None
    finally:
        staging.unlink(missing_ok=True)


@router.get("/forecasts")
def forecasts(dataset_id: str | None = None, provider: str | None = None,
              method: str | None = None, batch_date: date | None = None) -> ApiResponse[list[dict]]:
    if dataset_id is not None and dataset_id not in FIELD_TYPES:
        raise HTTPException(404, "Unknown dataset.")
    return success(forecast_catalog.list_batches(dataset_id, provider, method, batch_date))


def _grid(dataset_id, time, forecast_id, version=None):
    if dataset_id not in FIELD_TYPES:
        raise HTTPException(404, "Unknown dataset.")
    try:
        if forecast_id is not None:
            if version is not None:
                return forecast_catalog.field_grid(dataset_id, forecast_id, time, version)
            return forecast_catalog.grid_for(dataset_id, forecast_id, time)
        return service.current_grid(dataset_id, time)
    except forecast_catalog.UnknownBatch:
        raise HTTPException(404, "Forecast batch unavailable. Refresh the forecast list.") from None
    except KeyError:
        raise HTTPException(422, "Unknown time or missing NetCDF coordinate.") from None
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from None
    except service.SourceChanged:
        raise HTTPException(409, "Dataset changed. Refresh metadata.") from None
    except OSError:
        raise HTTPException(503, "Global NetCDF or its overview storage is unavailable.") from None


def published_grid(dataset_id: str, time: str | None = None,
                   forecast_id: str | None = None) -> service.Grid:
    return _grid(dataset_id, time, forecast_id)


def published_slice(dataset_id: str, time: str, version: str,
                    forecast_id: str | None = None) -> service.Grid:
    return _grid(dataset_id, time, forecast_id, version)


@router.get("/field/timeseries")
def timeseries(dataset_id: str, base_date: date, longitude: Annotated[float, Query(ge=-180, le=180)],
               latitude: Annotated[float, Query(ge=-90, le=90)],
               depth_m: Annotated[float, Query(ge=0, allow_inf_nan=False)],
               forecast_id: str | None = None) -> ApiResponse[dict]:
    if dataset_id not in FIELD_TYPES:
        raise HTTPException(404, "Unknown dataset.")
    try:
        return success(point_series(dataset_id, base_date, longitude, latitude, depth_m, forecast_id))
    except forecast_catalog.UnknownBatch:
        raise HTTPException(404, "Forecast batch unavailable.") from None
    except service.SourceChanged:
        raise HTTPException(409, "Data changed. Refresh the forecast list.") from None
    except OSError:
        raise HTTPException(503, "Point data unavailable. Refresh the forecast list.") from None
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/datasets")
def datasets() -> ApiResponse[list[dict[str, str]]]:
    entries = [{"dataset_id": key, "variable": field.variable} for key, field in FIELD_TYPES.items()
               if next(service.available_files(key), None)]
    return success(entries)


@router.get("/datasets/types")
def dataset_types() -> ApiResponse[list[FieldType]]:
    """List accepted upload categories, including those with no published days."""
    return success(list(FIELD_TYPES.values()))


@router.get("/datasets/{dataset_id}/metadata")
def metadata(grid: Annotated[service.Grid, Depends(published_grid)]) -> ApiResponse[dict]:
    return success(grid.metadata())


@dataclass
class Selection:
    grid: service.Grid
    time_index: int
    depth_index: int


def selection(grid: Annotated[service.Grid, Depends(published_slice)], version: str, time: str, depth_index: int,
              variable: str | None = None) -> Selection:
    if version != grid.public_version:
        raise HTTPException(409, "Dataset changed. Refresh metadata.")
    if variable is not None and variable != grid.variable:
        raise HTTPException(422, "Variable does not match the dataset.")
    if time not in grid.times or not 0 <= depth_index < len(grid.depths):
        raise HTTPException(422, "Time or depth is outside this dataset.")
    return Selection(grid, grid.times.index(time), depth_index)


Field = Annotated[Selection, Depends(selection)]


def parse_bbox(value):
    try:
        west, south, east, north = map(float, value.split(","))
        if (all(map(isfinite, (west, south, east, north))) and -90 <= south < north <= 90
                and -180 <= west <= 180 and -180 <= east <= 180 and west != east
                and (west, east) != (180, -180)):
            return west, south, east, north
    except ValueError:
        pass
    raise HTTPException(422, "Expected bbox=west,south,east,north in geographic degrees.")


@router.get("/field")
def manifest(request: Request, field: Field,
             degrees_per_pixel: Annotated[float, Query(gt=0, allow_inf_nan=False,
                 description="EPSG:4326 view resolution in degrees per CSS pixel")],
             previous_scale: Annotated[float | None, Query(gt=0, allow_inf_nan=False,
                 description="View resolution when the last change of sampling level was accepted")] = None,
             max_native_blocks: Annotated[int | None, Query(ge=1,
                 description="Optional native block budget for playback previews")] = None,
             bbox: str = "-180,-90,180,90") -> ApiResponse[dict]:
    grid = field.grid
    factor, blocks = grid.select_blocks(parse_bbox(bbox), degrees_per_pixel, previous_scale, max_native_blocks)
    time = grid.times[field.time_index]
    params = dict(dataset_id=grid.dataset_id, version=grid.public_version, variable=grid.variable,
                  time=time, depth_index=field.depth_index, factor=factor)
    if grid.forecast:
        params["forecast_id"] = grid.forecast["forecast_id"]
    base = request.url_for("field_block").path
    for block in blocks:
        query = urlencode(dict(params, row=block["block_row"], col=block["block_col"]))
        block["url"] = f"{base}?{query}"
    return success(dict(params, depth_m=grid.depths[field.depth_index],
                        aggregation="native" if factor == 1 else "area_weighted_mean",
                        blocks=blocks))


def accepts_gzip(header):
    preferences = {}
    for item in header.lower().split(","):
        name, _, params = item.partition(";")
        quality = 1.0
        if params:
            key, _, value = params.partition("=")
            try:
                quality = float(value) if key.strip() == "q" else 0
            except ValueError:
                quality = 0
        preferences[name.strip()] = quality
    return 0 < preferences.get("gzip", preferences.get("*", 0)) <= 1


@router.get("/field/block", response_class=Response,
            responses={200: {"content": {"application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}}}}})
def field_block(request: Request, field: Field, row: Annotated[int, Query(ge=0)],
                col: Annotated[int, Query(ge=0)], factor: int) -> Response:
    if factor not in service.FACTORS:
        raise HTTPException(422, "Invalid block sampling factor.")
    compressed = accepts_gzip(",".join(request.headers.getlist("accept-encoding")))
    try:
        data = service.block_bytes(field.grid, field.time_index, field.depth_index, factor, row, col,
                                   compressed=compressed)
    except IndexError:
        raise HTTPException(404, "Block outside grid.") from None
    except service.SourceChanged:
        raise HTTPException(409, "Dataset changed. Refresh metadata.") from None
    except OSError:
        raise HTTPException(503, "Field data is unavailable.") from None
    headers = {"Cache-Control": "private, max-age=31536000, immutable", "Vary": "Accept-Encoding"}
    if compressed:
        headers["Content-Encoding"] = "gzip"
    return Response(data, media_type="application/octet-stream", headers=headers)
