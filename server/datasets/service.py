"""Discover daily CMEMS fields and serve north-first numeric grids."""

from contextlib import contextmanager
import gzip
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import blake2s
from math import ceil
from pathlib import Path
import re
from time import monotonic
from threading import RLock

import h5py
import numpy as np
import xarray as xr

from server.datasets.cache import BlockCache
from server.datasets.field_types import FIELD_TYPES


DATA = Path(__file__).resolve().parents[2] / "data"
RAW = DATA / "raw"
SOURCE = DATA / "source"
DAY_SUFFIX = re.compile(r"_(\d{4}_\d{2}_\d{2})\.nc$")
OVERVIEW_FACTOR = 3
FACTORS = (1, OVERVIEW_FACTOR)
BLOCK = 256
# Serialize calls to the netCDF4 library. Published HDF5 reads use h5py.
IO_LOCK = RLock()


def daily_name(variable, day):
    return f"cmems_mod_glo_phy-{variable}_anfc_0.083deg_P1D-m_{day:%Y_%m_%d}.nc"


def daily_files(dataset_id):
    return sorted(p for p in (SOURCE / dataset_id).glob("*.nc") if DAY_SUFFIX.search(p.name))


def available_files(dataset_id):
    for path in daily_files(dataset_id):
        try:
            version = source_version(path)
            stamps = file_times(path, version)
        except (KeyError, TypeError, ValueError, OSError):
            continue
        yield path, version, stamps


def dataset_entries(published_only=False):
    return [dict(dataset_id=key, variable=spec.variable) for key, spec in FIELD_TYPES.items()
            if not published_only or next(available_files(key), None)]


def dataset_revisions(entries):
    """Detect daily additions, replacements and removals without reading field values."""
    revisions = []
    for entry in entries:
        key = entry["dataset_id"]
        for path in daily_files(key):
            try:
                revisions.append((key, source_version(path)))
            except OSError:
                # A publisher may be replacing the file during enumeration.
                continue
    return revisions


def source_version(path):
    stat = path.stat()
    day = DAY_SUFFIX.search(path.name)[1]
    # Atomic replacements have a new file identity even if size and mtime are preserved.
    identity = (stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_size, stat.st_mtime_ns)
    revision = blake2s(str(identity).encode(), digest_size=12).hexdigest()
    return f"daily2-{day}-{revision}"


@lru_cache(maxsize=4096)
def file_times(path, version):
    return tuple(prepare(path, version).times)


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
    direct: bool = False
    forecast: dict | None = None
    origins: tuple[str, ...] = ("unknown",)
    itemsize: int = 8

    @property
    def dataset_id(self):
        return self.forecast["dataset_id"] if self.forecast else self.path.parent.name

    @property
    def public_version(self):
        return self.forecast["forecast_id"] + "-" + self.version if self.forecast else self.version

    @property
    def variable(self):
        return FIELD_TYPES[self.dataset_id].variable

    @property
    def shape(self):
        return len(self.lat) - 1, len(self.lon) - 1

    def metadata(self, *, include_grid=True):
        height, width = self.shape
        edges = dict(longitude_edges=self.lon.tolist(), latitude_edges=self.lat.tolist()) if include_grid else {}
        return dict(self.forecast or {}, data_type="forecast" if self.forecast else "source",
                    dataset_id=self.dataset_id, version=self.public_version, variable=self.variable,
                    times=list(self.available_times), selected_time=self.selected_time,
                    depths_m=self.depths, units=self.units,
                    width=width, height=height, grid_id=f"global-v1-{width}x{height}", **edges,
                    available_factors=list(FACTORS),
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

    def select_blocks(self, bbox, degrees_per_pixel, previous_scale, max_native_blocks=None):
        factor = self.sampling_factor(degrees_per_pixel, previous_scale)
        blocks = list(self.blocks(factor, bbox))
        if factor == 1 and max_native_blocks is not None and len(blocks) > max_native_blocks:
            factor = OVERVIEW_FACTOR
            blocks = list(self.blocks(factor, bbox))
        return factor, blocks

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


DEPTH_ATOL = 1e-4
forecast_revision = 0


def layer_index(levels, depth):
    matches = np.flatnonzero(np.abs(np.asarray(levels, dtype=float) - depth) <= DEPTH_ATOL)
    if len(matches) > 1:
        raise ValueError("Ambiguous depth within 0.0001 m")
    return int(matches[0]) if len(matches) else None


def grid_edges():
    """Every accepted grid uses the same physical cell boundaries for maps and points."""
    return boundaries(GLOBAL_LON), boundaries(GLOBAL_LAT).clip(-90, 90)


def validate_axis(name, values, expected):
    if values.shape != expected.shape or not np.allclose(values, expected, rtol=0, atol=0.00004):
        raise ValueError(f"{name}: expected the complete CMEMS global 1/12 degree grid")


def validate_field(ds, variable):
    if variable not in ds.data_vars:
        raise ValueError(f"Missing variable {variable}")
    sizes = ds[variable].sizes
    if sizes.get("longitude") != len(GLOBAL_LON) or sizes.get("latitude") != len(GLOBAL_LAT):
        raise ValueError("Expected the complete CMEMS global 1/12 degree grid")
    field = ordered_field(ds, variable)
    lon = field.longitude.values.astype("float64")
    if lon[0] > GLOBAL_LON[0] + 0.00004 or lon[-1] > GLOBAL_LON[-1] + 0.00004:
        wrapped = (lon + 180) % 360 - 180
        wrapped[np.isclose(wrapped, 180, rtol=0, atol=0.00004)] = -180
        field = field.assign_coords(longitude=wrapped).sortby("longitude")
    for name, expected in (("latitude", GLOBAL_LAT), ("longitude", GLOBAL_LON)):
        axis = field[name]
        if axis.dims != (name,):
            raise ValueError(f"Invalid {name} dimension")
        validate_axis(name, axis.values, expected)
    if "depth" not in field.coords or field.depth.dims != ("depth",):
        raise ValueError("Explicit one-dimensional depth coordinates required")
    times, depths = field.time.values, field.depth.values
    if field.dtype.kind not in "iuf" or depths.dtype.kind not in "iuf":
        raise ValueError("Expected numeric field values and depths")
    if field.depth.attrs.get("units", "m") not in ("m", "meter", "meters", "metre", "metres"):
        raise ValueError("Expected depth in metres")
    if str(field.depth.attrs.get("positive", "down")).lower() != "down":
        raise ValueError("Depth must be positive downwards")
    validate_levels(times, depths, variable, field.attrs.get("units"))
    return field


def validate_levels(times, depths, variable, units):
    if (not np.issubdtype(times.dtype, np.datetime64) or not times.size or np.isnat(times).any()
            or np.unique(times).size != times.size or (times != times.astype("datetime64[s]")).any()):
        raise ValueError("Expected unique UTC timestamps with second precision")
    if (not depths.size or not np.isfinite(depths).all() or np.any(depths < 0)
            or np.any(np.diff(np.sort(depths.astype(float))) <= DEPTH_ATOL)):
        raise ValueError("Expected distinct, nonnegative depths in metres")
    supported = next((spec.units for spec in FIELD_TYPES.values() if spec.variable == variable), ())
    if units is not None and not isinstance(units, str):
        raise ValueError("Expected a text unit")
    if supported and units and units not in supported:
        raise ValueError(f"Unsupported physical units for {variable}")


class SourceChanged(Exception):
    pass


# Separate from the NetCDF4 writer lock. Only the final rename must wait for
# a published HDF5 reader on Windows. No handles survive a request.
PUBLISH_LOCK = RLock()
BLOCKS = BlockCache(0, 0, 60)


@contextmanager
def open_field(path):
    """Use h5netcdf for published NetCDF4 files; retain classic NC support."""
    with PUBLISH_LOCK:
        if h5py.is_hdf5(path):
            with xr.open_dataset(path, engine="h5netcdf", cache=False) as ds:
                yield ds
            return
    with IO_LOCK, xr.open_dataset(path, engine="netcdf4", cache=False) as ds:
        yield ds


# Two variables × (15 source days + 3 methods × 15 forecast days), plus headroom.
# Cache only validated grid descriptors, never file handles or field values.
@lru_cache(maxsize=128)
def prepare(path, version, dataset_id=None):
    with open_field(path) as ds:
        variable = FIELD_TYPES[dataset_id or path.parent.name].variable
        field = validate_field(ds, variable)
        lon, south = grid_edges()
        lat = south[::-1]
        times = [np.datetime_as_string(t, unit="s") + "Z" for t in field.time.values]
        day = DAY_SUFFIX.search(path.name)[1].replace("_", "-")
        if any(t[:10] != day for t in times):
            raise ValueError(f"Time coordinate conflicts with daily filename: {path.name}")
        grid = Grid(version, times, field.depth.values.tolist(), field.attrs.get("units", ""),
                    lon, lat, path, direct=direct_layout(ds, field),
                    origins=tuple(str(ds.attrs.get("source_origins", "unknown")).split(",")),
                    itemsize=max(4, field.dtype.itemsize))
    if source_version(path) != version:
        raise SourceChanged
    return grid


def direct_layout(ds, field):
    """Only bypass CF decoding for the writer's canonical unpacked, NaN-filled layout."""
    original = ds[field.name]
    encoding = original.encoding
    return (original.dims == ("time", "depth", "latitude", "longitude")
            and np.dtype(encoding["dtype"]).kind == "f"
            and encoding.get("_FillValue") is not None and np.isnan(encoding["_FillValue"])
            and not {"scale_factor", "add_offset", "missing_value"}.intersection(encoding)
            and encoding.get("chunksizes") is not None
            and all(np.array_equal(original[k].values, field[k].values)
                    for k in ("latitude", "longitude")))


class Catalog:
    def __init__(self):
        self.lock = RLock()
        self.index = {}
        self.times = ()
        self.checked = 0
        self.modified = None

    def lookup(self, dataset_id, time):
        folder = SOURCE / dataset_id
        with self.lock:
            modified = folder.stat().st_mtime_ns
            selected = time or (self.times[-1] if self.times else None)
            cached = self.index.get(selected)
            refresh = modified != self.modified or monotonic() - self.checked >= 5
            if cached and not refresh:
                try:
                    refresh = source_version(cached[0]) != cached[1]
                except FileNotFoundError:
                    refresh = True
            if refresh:
                index = {}
                days = set()
                for path, version, stamps in available_files(dataset_id):
                    day = DAY_SUFFIX.search(path.name)[1]
                    if day in days:
                        raise ValueError(f"Multiple files for {dataset_id} on {day}")
                    days.add(day)
                    for stamp in stamps:
                        index[stamp] = (path, version)
                self.index = index
                self.times = tuple(sorted(index))
                self.modified = modified
                self.checked = monotonic()
            if not self.times:
                raise FileNotFoundError(f"No daily files for {dataset_id}")
            selected = self.times[-1] if time is None else time
            path, version = self.index[selected]
            times = self.times
        return replace(prepare(path, version), available_times=times, selected_time=selected)


@lru_cache(maxsize=32)
def catalog(folder):
    return Catalog()


def current_grid(dataset_id, time=None):
    return catalog(SOURCE / dataset_id).lookup(dataset_id, time)


def read_cells(path, variable, direct, t, z, rows, cols):
    """Read south-first file coordinates without retaining a file descriptor."""
    if direct:
        with PUBLISH_LOCK, h5py.File(path, "r") as nc:
            return nc[variable][t, z, rows, cols]
    with open_field(path) as ds:
        field = validate_field(ds, variable)
        return field.isel(time=t, depth=z, latitude=rows, longitude=cols).values


@lru_cache(maxsize=8192)
def wet_layer(path, version, variable, direct, time, level, height):
    """Check native cells, not coordinates. Never cache a result across replacements."""
    found = any(np.isfinite(read_cells(path, variable, direct, time, level,
                                       slice(y, y + 256), slice(None))).any()
                for y in range(0, height, 256))
    if source_version(path) != version:
        raise SourceChanged
    return found


def weighted(values, grid, y, x, factor):
    height, width = values.shape
    lat_weight = -np.diff(np.sin(np.deg2rad(grid.lat[y:y+height+1])))
    lon_weight = np.diff(np.deg2rad(grid.lon[x:x+width+1]))
    weights = lat_weight[:, None] * lon_weight
    valid = np.isfinite(values)
    columns = np.arange(0, width, factor)
    rows = np.arange(0, height, factor)

    def group_sum(array):
        return np.add.reduceat(np.add.reduceat(array, columns, axis=1), rows, axis=0)

    numerator = group_sum(np.where(valid, values, 0) * weights)
    denominator = group_sum(np.where(valid, weights, 0))
    output = np.full(numerator.shape, np.nan, dtype="<f4")
    np.divide(numerator, denominator, out=output, where=denominator > 0)
    return output


def block_bytes(grid, t, z, factor, row, col, *, compressed=False):
    block = grid.block(factor, row, col)
    key = (grid.path, grid.version, t, z, factor, row, col)

    def read():
        y, x = block["source_row_start"], block["source_col_start"]
        stop = grid.shape[0] - y
        values = read_cells(grid.path, grid.variable, grid.direct, t, z,
                            slice(stop - block["source_height"], stop),
                            slice(x, x + block["source_width"]))[::-1]
        if source_version(grid.path) != grid.version:
            raise SourceChanged
        if factor > 1:
            values = weighted(values, grid, y, x, factor)
        return np.ascontiguousarray(values, dtype="<f4").tobytes()

    def encode():
        # Share any raw hit or in-flight read, but only retain the requested HTTP variant.
        return gzip.compress(BLOCKS.get(key, read, retain=False), compresslevel=1, mtime=0)

    if source_version(grid.path) != grid.version:
        raise SourceChanged
    return BLOCKS.get((*key, "gzip"), encode) if compressed else BLOCKS.get(key, read)
