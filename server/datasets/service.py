"""Versioned, north-first salinity grids for the published global CMEMS subset."""

from dataclasses import dataclass
from functools import lru_cache
from math import ceil
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

import numpy as np
import xarray as xr


DATA = Path(__file__).resolve().parents[2] / "data"
SOURCE = DATA / "raw/cmems_mod_glo_phy-so_anfc_0.083deg_P1D-m_1796779997291.nc"
CACHE = DATA / "derived/global-salinity"
DATASET_ID = "global-salinity"
OVERVIEW_FACTOR = 3
FACTORS = (1, OVERVIEW_FACTOR)
BLOCK = 256
# netCDF4/HDF5 reads must not overlap across FastAPI worker threads.
IO_LOCK = RLock()


def source_version() -> str:
    stat = SOURCE.stat()
    return f"area1-{stat.st_size:x}-{stat.st_mtime_ns:x}"


def boundaries(centers: np.ndarray) -> np.ndarray:
    centers = centers.astype("float64")
    mid = (centers[:-1] + centers[1:]) / 2
    return np.r_[2 * centers[0] - mid[0], mid, 2 * centers[-1] - mid[-1]]


@dataclass
class Grid:
    version: str
    times: list[str]
    depths: list[float]
    units: str
    lon: np.ndarray  # ascending cell edges in unwrapped longitude
    lat: np.ndarray  # descending cell edges, clipped at poles

    @property
    def shape(self):
        return len(self.lat) - 1, len(self.lon) - 1

    def metadata(self):
        height, width = self.shape
        return dict(dataset_id=DATASET_ID, version=self.version, variable="so",
                    times=self.times, depths_m=self.depths, units=self.units,
                    width=width, height=height, longitude_edges=self.lon.tolist(),
                    latitude_edges=self.lat.tolist(), available_factors=list(FACTORS),
                    block_size=BLOCK, crs="EPSG:4326", dtype="float32", byte_order="little",
                    nodata="NaN", row_order="north_to_south", col_order="west_to_east")

    def sampling_factor(self, degrees_per_pixel, previous_scale=None):
        """Select a grid for an EPSG:4326 view measured in CSS pixels."""
        native_step = (self.lon[-1] - self.lon[0]) / self.shape[1]

        nominal = OVERVIEW_FACTOR * native_step / 1.5
        threshold = nominal
        if previous_scale is not None:
            threshold = nominal * (9 if previous_scale >= nominal else 11) / 10
        return OVERVIEW_FACTOR if degrees_per_pixel >= threshold else 1

    def block(self, factor, row, col):
        height, width = self.shape
        y, x = row * BLOCK * factor, col * BLOCK * factor
        if min(row, col) < 0 or y >= height or x >= width:
            raise IndexError("Block outside grid")
        end_y, end_x = min(y + BLOCK * factor, height), min(x + BLOCK * factor, width)
        return dict(block_row=row, block_col=col, source_row_start=y, source_col_start=x,
                    source_width=end_x-x, source_height=end_y-y,
                    width=ceil((end_x-x)/factor), height=ceil((end_y-y)/factor),
                    bbox=[self.lon[x], self.lat[end_y], self.lon[end_x], self.lat[y]])

    def blocks(self, factor, bbox):
        west, south, east, north = bbox
        if east < west:
            east += 360
        height, width = self.shape
        for row in range(ceil(height / (BLOCK * factor))):
            for col in range(ceil(width / (BLOCK * factor))):
                block = self.block(factor, row, col)
                w, s, e, n = block["bbox"]
                if s < north and n > south and any(
                    w + shift < east and e + shift > west for shift in (-360, 0, 360)
                ):
                    yield block


def read_window(so, t, z, start, stop, left, right):
    height = so.sizes["latitude"]
    window = so.isel(time=t, depth=z, latitude=slice(height-stop, height-start),
                     longitude=slice(left, right))
    return window.values[::-1]


def overview_path(version, t, z, factor):
    return CACHE / version / f"so-{t}-{z}-{factor}.npy"


def write_overview(so, grid, t, z, factor):
    path = overview_path(grid.version, t, z, factor)
    if path.is_file():
        return
    height, width = grid.shape
    lat_weight = -np.diff(np.sin(np.deg2rad(grid.lat)))
    lon_weight = np.diff(np.deg2rad(grid.lon))
    columns = np.arange(0, width, factor)
    output = np.full((ceil(height/factor), len(columns)), np.nan, dtype="<f4")
    # Each band ends on an aggregation boundary, including the last partial group.
    for start in range(0, height, 64 * factor):
        stop = min(start + 64 * factor, height)
        values = read_window(so, t, z, start, stop, 0, width)
        weights = lat_weight[start:stop, None] * lon_weight
        valid = np.isfinite(values)
        rows = np.arange(0, stop-start, factor)

        def group_sum(array):
            return np.add.reduceat(np.add.reduceat(array, columns, axis=1), rows, axis=0)

        numerator = group_sum(np.where(valid, values, 0) * weights)
        denominator = group_sum(np.where(valid, weights, 0))
        target = output[start//factor:start//factor+len(rows)]
        np.divide(numerator, denominator, out=target, where=denominator > 0)

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(dir=path.parent, delete=False)
    staging_path = Path(temporary.name)
    try:
        with temporary:
            np.save(temporary, output, allow_pickle=False)
        staging_path.replace(path)
    finally:
        staging_path.unlink(missing_ok=True)


class SourceChanged(Exception):
    pass


@lru_cache(maxsize=1)
def prepare(version):
    with xr.open_dataset(SOURCE, engine="netcdf4", cache=False) as ds:
        # This product is cyclic. Its first cell straddles -180 degrees.
        lon = boundaries(ds.longitude.values)
        lon[-1] = lon[0] + 360
        lat = boundaries(ds.latitude.values)[::-1].clip(-90, 90)
        grid = Grid(version, [np.datetime_as_string(t, unit="s") + "Z" for t in ds.time.values],
                    ds.depth.values.tolist(), ds.so.attrs["units"], lon, lat)
        for t in range(len(grid.times)):
            for z in range(len(grid.depths)):
                write_overview(ds.so, grid, t, z, OVERVIEW_FACTOR)
    if source_version() != version:
        raise SourceChanged
    return grid


def current_grid():
    with IO_LOCK:
        return prepare(source_version())


def block_bytes(grid, t, z, factor, row, col):
    block = grid.block(factor, row, col)
    if factor == 1:
        y, x = block["source_row_start"], block["source_col_start"]
        with IO_LOCK, xr.open_dataset(SOURCE, engine="netcdf4", cache=False) as ds:
            values = read_window(ds.so, t, z, y, y+block["height"], x, x+block["width"])
            if source_version() != grid.version:
                raise SourceChanged
    else:
        layer = np.load(overview_path(grid.version, t, z, factor), mmap_mode="r", allow_pickle=False)
        y, x = row * BLOCK, col * BLOCK
        values = layer[y:y+block["height"], x:x+block["width"]]
    return np.ascontiguousarray(values, dtype="<f4").tobytes()
