from dataclasses import dataclass
from datetime import date
from hashlib import blake2s
from math import isfinite
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from server.api import schemas
from server.api.responses import ApiResponse, errors, success
from server.datasets import forecast_catalog, service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.timeseries import point_series

router = APIRouter(tags=["Datasets"])


@router.get("/forecasts", responses={**errors(404, 503), 304: {"description": "Unchanged forecast directory"}})
def forecasts(dataset_id: str | None = None, provider: str | None = None,
              method: str | None = None,
              if_none_match: Annotated[str | None, Header()] = None,
              response: Response = None) -> ApiResponse[list[schemas.ForecastSeries]]:
    if dataset_id is not None and dataset_id not in FIELD_TYPES:
        raise HTTPException(404, "Unknown dataset.")
    entries = forecast_catalog.list_series(dataset_id, provider, method)
    return directory_response(entries, if_none_match, response)


def directory_response(entries, if_none_match, response, revisions=()):
    if response is not None:
        tag = blake2s(repr((entries, revisions)).encode(), digest_size=16).hexdigest()
        headers = {"ETag": f'W/"{tag}"', "Cache-Control": "private, no-cache"}
        if if_none_match and any(t.strip().removeprefix("W/") in ("*", f'"{tag}"')
                                 for t in if_none_match.split(",")):
            return Response(status_code=304, headers=headers)
        response.headers.update(headers)
    return success(entries)


def published_grid(dataset_id: str, time: str | None = None, forecast_id: str | None = None) -> service.Grid:
    if dataset_id not in FIELD_TYPES:
        raise HTTPException(404, "Unknown dataset.")
    try:
        return forecast_catalog.select_grid(dataset_id, time, forecast_id)
    except forecast_catalog.UnknownSeries:
        raise HTTPException(404, "Forecast series unavailable. Refresh the forecast list.") from None
    except KeyError:
        raise HTTPException(422, "Unknown time or missing NetCDF coordinate.") from None
    except ValueError:
        raise HTTPException(503, "Dataset unavailable.") from None
    except service.SourceChanged:
        raise HTTPException(409, "Dataset changed. Refresh metadata.") from None
    except OSError:
        raise HTTPException(503, "Global NetCDF is unavailable.") from None


@router.get("/field/timeseries", responses=errors(404, 409, 503))
def timeseries(dataset_id: str, base_date: date, longitude: Annotated[float, Query(ge=-180, le=180)],
               latitude: Annotated[float, Query(ge=-90, le=90)],
               depth_m: Annotated[float, Query(ge=0, allow_inf_nan=False)],
               forecast_id: str | None = None) -> ApiResponse[schemas.TimeSeries]:
    if dataset_id not in FIELD_TYPES:
        raise HTTPException(404, "Unknown dataset.")
    try:
        return success(point_series(dataset_id, base_date, longitude, latitude, depth_m, forecast_id))
    except forecast_catalog.UnknownSeries:
        raise HTTPException(404, "Forecast series unavailable.") from None
    except service.SourceChanged:
        raise HTTPException(409, "Data changed. Refresh the forecast list.") from None
    except OSError:
        raise HTTPException(503, "Point data unavailable. Refresh the forecast list.") from None
    except (ValueError, OverflowError):
        raise HTTPException(422, "Invalid point, date or layer.") from None


@router.get("/datasets", responses={304: {"description": "Unchanged source directory"}})
def datasets(if_none_match: Annotated[str | None, Header()] = None,
             response: Response = None) -> ApiResponse[list[schemas.Dataset]]:
    entries = service.dataset_entries(published_only=True)
    revisions = service.dataset_revisions(entries) if response is not None else ()
    return directory_response(entries, if_none_match, response, revisions)


@router.get("/datasets/types")
def dataset_types() -> ApiResponse[list[schemas.Dataset]]:
    return success(service.dataset_entries())


@router.get("/datasets/{dataset_id}/metadata", responses=errors(404, 409, 503))
def metadata(grid: Annotated[service.Grid, Depends(published_grid)], include_grid: bool = True
             ) -> ApiResponse[schemas.SourceMetadata | schemas.ForecastMetadata]:
    return success(grid.metadata(include_grid=include_grid))


@dataclass
class Selection:
    grid: service.Grid
    time_index: int
    depth_index: int


def selection(grid: Annotated[service.Grid, Depends(published_grid)], version: str, time: str, depth_index: int,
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


@router.get("/field", responses=errors(404, 409, 503))
def manifest(request: Request, field: Field,
             degrees_per_pixel: Annotated[float, Query(gt=0, allow_inf_nan=False,
                 description="EPSG:4326 view resolution in degrees per CSS pixel")],
             previous_scale: Annotated[float | None, Query(gt=0, allow_inf_nan=False,
                 description="View resolution when the last change of sampling level was accepted")] = None,
             max_native_blocks: Annotated[int | None, Query(ge=1,
                 description="Optional native block budget for playback previews")] = None,
             bbox: str = "-180,-90,180,90") -> ApiResponse[schemas.Manifest]:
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
                        scale_factor=grid.sampling_factor(degrees_per_pixel, previous_scale),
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
            responses={**errors(404, 409, 503), 200: {"content": {"application/octet-stream": {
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
