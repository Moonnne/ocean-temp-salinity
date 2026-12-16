"""CPU prediction on overlapping native-grid patches, one depth per idle job."""
from functools import lru_cache
import json
from pathlib import Path

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.forecasting.repository import read_band
from .features import DEPTHS, SIZE, encode


@lru_cache(maxsize=2)
def load_model(key):
    import onnxruntime as ort

    path = Path(__file__).with_name("v1") / f"{key}.onnx"
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    meta = json.loads(session.get_modelmeta().custom_metadata_map["zlb"])
    if (meta["dataset"] != key or meta["method"] != ZlbV1.name or tuple(meta["depths"]) != DEPTHS
            or meta["units"] not in FIELD_TYPES[key].units):
        raise ValueError("Unexpected zlb model metadata")
    return session, meta["stats"]


def origins(length, periodic):
    # Evenly distribute the overlap. Latitude ends exactly at the poles of the grid.
    stride = 96
    span = length if periodic else length - SIZE
    count = (span + stride - 1) // stride
    return np.linspace(0, span, count + 1, dtype=int)[:count + int(not periodic)]


class ZlbV1:
    name = "zlb-v1"
    history_days = 7
    depths = DEPTHS

    def predict(self, frames, depth, leads, idle):
        base = frames[-1]
        key = base.grid.dataset_id
        height, width = base.grid.shape
        if min(height, width) < SIZE:
            raise ValueError("Grid smaller than a zlb patch")
        z = service.layer_index(DEPTHS, depth)
        session, stats = load_model(key)
        channels = np.asarray(leads) - 1
        # Keep only the requested horizons. Taper edges to blend overlapping predictions.
        ramp = np.minimum(np.arange(1, SIZE + 1), np.arange(SIZE, 0, -1)).clip(max=32)
        weight = np.outer(ramp, ramp).astype(np.float32)
        total = np.zeros((height, width), np.float32)
        result = None
        for row in origins(height, False):
            if not idle():
                return None
            rows = slice(row, row + SIZE)
            band = read_band(frames, depth, rows)
            if result is None:
                result = np.zeros((len(leads), height, width), dtype=band.values.dtype)
            for col in origins(width, True):
                if not idle():
                    return None
                cols = (col + np.arange(SIZE)) % width
                patch = band.values[:, :, cols].astype(np.float32, copy=False)
                if not np.isfinite(patch[-1]).any():
                    continue
                x = encode(patch, base.stamp.date(), DEPTHS[z], band.latitude, band.longitude[cols], stats[z])
                delta, = session.run(None, {"features": x[None]})
                result[:, rows, cols] += delta[0, channels] * weight
                total[rows, cols] += weight

        grid = base.grid
        initial = service.read_cells(grid.path, grid.variable, grid.direct, base.time,
                                     service.layer_index(grid.depths, depth), slice(None), slice(None))
        wet = np.isfinite(initial)
        if not wet.any():
            return None
        if (total[wet] <= 0).any():
            raise ValueError("Incomplete zlb coverage")
        total[~wet] = 1
        for plane in result:
            plane /= total
            plane *= stats[z][1]
            plane += initial
            if not np.array_equal(np.isfinite(plane), wet):
                raise ValueError("zlb prediction changed the ocean mask")
            if grid.variable == "so":
                np.maximum(plane, 0, out=plane)
        return result
