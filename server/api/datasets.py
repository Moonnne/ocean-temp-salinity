from dataclasses import dataclass
from math import isfinite
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from server.api.responses import ApiResponse, success
from server.datasets import service

router = APIRouter(tags=["Salinity"])


def published_grid(dataset_id: str) -> service.Grid:
    if dataset_id != service.DATASET_ID:
        raise HTTPException(404, "Unknown dataset.")
    try:
        return service.current_grid()
    except service.SourceChanged:
        raise HTTPException(409, "Dataset changed. Refresh metadata.") from None
    except OSError:
        raise HTTPException(503, "Global NetCDF or its overview storage is unavailable.") from None


Grid = Annotated[service.Grid, Depends(published_grid)]


@router.get("/datasets")
def datasets() -> ApiResponse[list[dict[str, str]]]:
    entries = [{"dataset_id": service.DATASET_ID, "variable": "so"}] if service.SOURCE.is_file() else []
    return success(entries)


@router.get("/datasets/{dataset_id}/metadata")
def metadata(grid: Grid) -> ApiResponse[dict]:
    return success(grid.metadata())


@dataclass
class Selection:
    grid: service.Grid
    time_index: int
    depth_index: int


def selection(grid: Grid, version: str, time: str, depth_index: int,
              variable: str = "so") -> Selection:
    if version != grid.version:
        raise HTTPException(409, "Dataset changed. Refresh metadata.")
    if variable != "so":
        raise HTTPException(422, "Expected variable so.")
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
             bbox: str = "-180,-90,180,90") -> ApiResponse[dict]:
    grid = field.grid
    factor = grid.sampling_factor(degrees_per_pixel, previous_scale)
    time = grid.times[field.time_index]
    params = dict(dataset_id=service.DATASET_ID, version=grid.version, variable="so",
                  time=time, depth_index=field.depth_index, factor=factor)
    base = request.url_for("field_block").path
    bounds = parse_bbox(bbox)
    blocks = list(grid.blocks(factor, bounds))
    for block in blocks:
        query = urlencode(dict(params, row=block["block_row"], col=block["block_col"]))
        block["url"] = f"{base}?{query}"
    return success(dict(params, depth_m=grid.depths[field.depth_index],
                        aggregation="native" if factor == 1 else "area_weighted_mean",
                        blocks=blocks))


@router.get("/field/block", response_class=Response,
            responses={200: {"content": {"application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}}}}})
def field_block(field: Field, row: Annotated[int, Query(ge=0)],
                col: Annotated[int, Query(ge=0)], factor: int) -> Response:
    if factor not in service.FACTORS:
        raise HTTPException(422, "Invalid block sampling factor.")
    try:
        data = service.block_bytes(field.grid, field.time_index, field.depth_index, factor, row, col)
    except IndexError:
        raise HTTPException(404, "Block outside grid.") from None
    except service.SourceChanged:
        raise HTTPException(409, "Dataset changed. Refresh metadata.") from None
    except OSError:
        raise HTTPException(503, "Salinity data is unavailable.") from None
    return Response(data, media_type="application/octet-stream",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})
