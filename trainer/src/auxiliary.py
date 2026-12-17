"""Private trainer inputs. A surface height has one plane shared across target depths."""
from dataclasses import dataclass
import os

import numpy as np

from server.datasets import service
from server.datasets.preprocess import write_day
from server.forecasting.models.zlb.features import DEPTHS
from .settings import AUXILIARY, SOURCE


def path_for(key, day):
    group = "global-currents" if key in ("uo", "vo") else "global-sea-level"
    return SOURCE / group / f"{AUXILIARY[key]}_{key}_{day:%Y_%m_%d}.nc"


def levels(key):
    return (0.,) if key == "zos" else DEPTHS


def validate(ds, key):
    # The shared NC writer uses T/Z/Y/X. Add just one surface index for 2-D SSH.
    if key == "zos" and "depth" not in ds[key].dims:
        ds = ds[[key]].expand_dims(depth=[0.])
    field = service.validate_field(ds, key)
    unit = field.attrs.get("units")
    if key == "zos":
        if unit not in ("m", "meter", "metre", "meters", "metres") or not np.array_equal(field.depth, [0.]):
            raise ValueError("Expected sea surface height in metres")
    elif unit not in ("m/s", "m s-1", "m s^-1", "m s**-1", "m.s-1"):
        raise ValueError(f"Expected {key} in metres per second")
    return field


@dataclass(frozen=True)
class DailyInput:
    variable: str
    units: str
    times: list[str]
    version: str
    shape: tuple[int, int]
    direct: bool = True


def inspect(path, key, day):
    version = service.source_version(path)
    with service.open_field(path) as ds:
        field = validate(ds, key)
        if not service.direct_layout(ds, field) or field.sizes["time"] != 1:
            raise ValueError(f"Expected unpacked single-day field in {path}")
        stamp = field.time.values[0]
        if stamp.astype("datetime64[D]") != np.datetime64(day):
            raise ValueError(f"Unexpected UTC date in {path}")
        if field.sizes["depth"] != len(levels(key)):
            raise ValueError(f"Incomplete depth set in {path}")
        indices = tuple(service.layer_index(field.depth.values, z) for z in levels(key))
        if None in indices:
            raise ValueError(f"Incorrect native depths in {path}")
        time = str(np.datetime_as_string(stamp, unit="s")) + "Z"
        grid = DailyInput(key, field.attrs["units"], [time], version, field.shape[-2:])
        return grid, indices


def publish(tmp, key, day, field):
    target = path_for(key, day)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_day(tmp, field, None)
    grid, indices = inspect(tmp, key, day)
    if not all(service.wet_layer(tmp, grid.version, key, True, 0, z, grid.shape[0]) for z in indices):
        raise ValueError(f"Empty {key} plane on {day}")
    os.replace(tmp, target)
