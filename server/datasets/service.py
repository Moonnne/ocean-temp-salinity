"""Discover daily CMEMS fields and serve north-first numeric grids."""

from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import RLock

import numpy as np
import xarray as xr

from server.datasets.field_types import FIELD_TYPES


DATA = Path(__file__).resolve().parents[2] / "data"
RAW = DATA / "raw"
SOURCE = DATA / "source"
CACHE = DATA / "derived"
DAY_SUFFIX = re.compile(r"_(\d{4}_\d{2}_\d{2})\.nc$")
OVERVIEW_FACTOR = 3
FACTORS = (1, OVERVIEW_FACTOR)
BLOCK = 256
# netCDF4/HDF5 reads must not overlap across FastAPI worker threads.
IO_LOCK = RLock()


def daily_name(variable, day):
    return f"cmems_mod_glo_phy-{variable}_anfc_0.083deg_P1D-m_{day:%Y_%m_%d}.nc"


def daily_files(dataset_id):
    return sorted(p for p in (SOURCE / dataset_id).glob("*.nc") if DAY_SUFFIX.search(p.name))


def available_files(dataset_id):
    for path in daily_files(dataset_id):
        with IO_LOCK:
            try:
                version = source_version(path)
                stamps = file_times(path, version)
            except (KeyError, TypeError, ValueError, OSError):
                continue
        yield path, version, stamps


def source_version(path):
    stat = path.stat()
    day = DAY_SUFFIX.search(path.name)[1]
    return f"daily1-{day}-{stat.st_size:x}-{stat.st_mtime_ns:x}"


@lru_cache(maxsize=4096)
def file_times(path, version):
    with xr.open_dataset(path, engine="netcdf4") as ds:
        field = validate_field(ds, FIELD_TYPES[path.parent.name].variable)
        times = tuple(np.datetime_as_string(t, unit="s") + "Z" for t in field.time.values)
    day = DAY_SUFFIX.search(path.name)[1].replace("_", "-")
    if not times or any(t[:10] != day for t in times) or len(set(times)) != len(times):
        raise ValueError(f"Time coordinate conflicts with daily filename: {path.name}")
    return times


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
    path: Path | None = None
    available_times: tuple = ()
    selected_time: str = ""

    @property
    def dataset_id(self):
        return self.path.parent.name

    @property
    def variable(self):
        return FIELD_TYPES[self.dataset_id].variable

    @property
    def shape(self):
        return len(self.lat) - 1, len(self.lon) - 1

    def metadata(self):
        height, width = self.shape
        return dict(dataset_id=self.dataset_id, version=self.version, variable=self.variable,
                    times=list(self.available_times), selected_time=self.selected_time,
                    depths_m=self.depths, units=self.units,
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


def read_window(field, t, z, start, stop, left, right):
    height = field.sizes["latitude"]
    window = field.isel(time=t, depth=z, latitude=slice(height-stop, height-start),
                        longitude=slice(left, right))
    return window.transpose("latitude", "longitude").values[::-1]


def ordered_field(ds, variable):
    field = ds[variable]
    if "depth" in field.coords and "depth" not in field.dims:
        field = field.expand_dims("depth")
    if set(field.dims) != {"time", "depth", "latitude", "longitude"}:
        raise ValueError(f"Expected time, depth, latitude and longitude on {variable}")
    for axis in ("longitude", "latitude"):
        delta = np.diff(field[axis].values)
        if len(delta) and np.all(delta < 0):
            field = field.isel({axis: slice(None, None, -1)})
        elif not len(delta) or not np.all(delta > 0):
            raise ValueError(f"Expected a monotonic {axis} coordinate")
    return field


# Published CMEMS global ocean grid (southern limit 80 S).
GLOBAL_LAT = -80 + np.arange(2041) / 12
GLOBAL_LON = -180 + np.arange(4320) / 12


def validate_field(ds, variable):
    if variable not in ds.data_vars:
        raise ValueError(f"Missing variable {variable}")
    field = ordered_field(ds, variable)
    lon = field.longitude.values.astype("float64")
    if lon[0] > GLOBAL_LON[0] + 0.00004 or lon[-1] > GLOBAL_LON[-1] + 0.00004:
        wrapped = (lon + 180) % 360 - 180
        wrapped[np.isclose(wrapped, 180, rtol=0, atol=0.00004)] = -180
        field = field.assign_coords(longitude=wrapped).sortby("longitude")
    for name, expected in (("latitude", GLOBAL_LAT), ("longitude", GLOBAL_LON)):
        axis = field[name]
        if axis.dims != (name,) or axis.size != len(expected) or not np.allclose(
                axis.values, expected, rtol=0, atol=0.00004):
            raise ValueError(f"{name}: expected the complete CMEMS global 1/12 degree grid")
    times, depths = field.time.values, field.depth.values
    if field.dtype.kind not in "iuf" or depths.dtype.kind not in "iuf":
        raise ValueError("Expected numeric field values and depths")
    if field.depth.attrs.get("units", "m") not in ("m", "meter", "meters", "metre", "metres"):
        raise ValueError("Expected depth in metres")
    if (not np.issubdtype(times.dtype, np.datetime64) or not times.size or np.isnat(times).any()
            or np.unique(times).size != times.size or (times != times.astype("datetime64[s]")).any()):
        raise ValueError("Expected unique UTC timestamps with second precision")
    if not depths.size or not np.isfinite(depths).all() or np.unique(depths).size != depths.size:
        raise ValueError("Expected finite, unique depth levels")
    return field


def overview_path(grid, t, z, factor):
    return CACHE / grid.dataset_id / grid.version / f"{grid.variable}-{t}-{z}-{factor}.npy"


def write_overview(field, grid, t, z, factor):
    path = overview_path(grid, t, z, factor)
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
        values = read_window(field, t, z, start, stop, 0, width)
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


@lru_cache(maxsize=32)
def prepare(path, version):
    with xr.open_dataset(path, engine="netcdf4", cache=False) as ds:
        variable = FIELD_TYPES[path.parent.name].variable
        field = ordered_field(ds, variable)
        lon = boundaries(field.longitude.values)
        if np.isclose(lon[-1] - lon[0], 360):
            lon[-1] = lon[0] + 360
        lat = boundaries(field.latitude.values)[::-1].clip(-90, 90)
        grid = Grid(version, [np.datetime_as_string(t, unit="s") + "Z" for t in ds.time.values],
                    field.depth.values.tolist(), field.attrs.get("units", ""), lon, lat, path)
    if source_version(path) != version:
        raise SourceChanged
    return grid


def current_grid(dataset_id, time=None):
    with IO_LOCK:
        index = {}
        days = set()
        for path, version, stamps in available_files(dataset_id):
            day = DAY_SUFFIX.search(path.name)[1]
            if day in days:
                raise ValueError(f"Multiple files for {dataset_id} on {day}")
            days.add(day)
            for stamp in stamps:
                index[stamp] = (path, version)
        if not index:
            raise FileNotFoundError(f"No daily files for {dataset_id}")
        times = tuple(sorted(index))
        selected = times[-1] if time is None else time
        return replace(prepare(*index[selected]), available_times=times, selected_time=selected)


def block_bytes(grid, t, z, factor, row, col):
    block = grid.block(factor, row, col)
    if factor == 1:
        y, x = block["source_row_start"], block["source_col_start"]
        with IO_LOCK, xr.open_dataset(grid.path, engine="netcdf4", cache=False) as ds:
            values = read_window(ordered_field(ds, grid.variable), t, z, y, y+block["height"], x, x+block["width"])
            if source_version(grid.path) != grid.version:
                raise SourceChanged
    else:
        path = overview_path(grid, t, z, factor)
        if not path.is_file():
            with IO_LOCK, xr.open_dataset(grid.path, engine="netcdf4", cache=False) as ds:
                if source_version(grid.path) != grid.version:
                    raise SourceChanged
                write_overview(ordered_field(ds, grid.variable), grid, t, z, factor)
        layer = np.load(path, mmap_mode="r", allow_pickle=False)
        y, x = row * BLOCK, col * BLOCK
        values = layer[y:y+block["height"], x:x+block["width"]]
    return np.ascontiguousarray(values, dtype="<f4").tobytes()
