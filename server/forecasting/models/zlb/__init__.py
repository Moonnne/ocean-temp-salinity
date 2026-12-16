"""CPU prediction on overlapping native-grid patches, resumable between patches."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.forecasting.contract import finalize
from server.forecasting.repository import read_band
from .features import DEPTHS, SIZE, encode


@lru_cache(maxsize=2)
def load_model(key):
    import onnxruntime as ort

    path = Path(__file__).with_name("v1") / f"{key}.onnx"
    manifest = json.loads(path.with_name("manifest.json").read_text(encoding="utf-8"))
    record = manifest["models"][key]
    payload = path.read_bytes()
    if (manifest["method"] != ZlbV1.name or tuple(manifest["depths"]) != DEPTHS
            or hashlib.sha256(payload).hexdigest() != record["sha256"]):
        raise ValueError("Unexpected zlb release or SHA-256")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(payload, options, providers=["CPUExecutionProvider"])
    meta = json.loads(session.get_modelmeta().custom_metadata_map["zlb"])
    if (meta["dataset"] != key or meta["method"] != ZlbV1.name or tuple(meta["depths"]) != DEPTHS
            or meta["units"] not in FIELD_TYPES[key].units or meta["units"] != record["units"]
            or meta["epochs"] != record["epochs"]):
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

    @staticmethod
    def working_bytes(frames, count):
        """Conservative estimate for the stack, overlap buffers and single-plane read."""
        h, w = frames[-1].grid.shape
        item = max(f.grid.itemsize for f in frames)
        return max(h * w, SIZE * w * (2 * len(frames) + 2 * count + 2)) * item + (8 << 20)

    def predict(self, frames, depth, leads, idle):
        """Convenience adapter for offline comparisons. The worker consumes bands directly."""
        output = None
        for item in self.bands(frames, depth, leads, idle):
            if item is None:
                return None
            row, band = item
            if output is None:
                output = np.empty((len(leads), *frames[-1].grid.shape), band.dtype)
            output[:, row:row + band.shape[1]] = band
        return output

    def bands(self, frames, depth, leads, idle):
        """Yield finalized rows in order. None suspends without keeping an NC handle open."""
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
        total = np.zeros((SIZE, width), np.float32)
        result = None
        starts = origins(height, False)
        for row, stop in zip(starts, [*starts[1:], height], strict=True):
            if not idle():
                yield None
            rows = slice(row, row + SIZE)
            band = read_band(frames, depth, rows)
            if len(band.values) != self.history_days:
                raise ValueError("Missing zlb history")
            if result is None:
                result = np.zeros((len(leads), SIZE, width), dtype=band.values.dtype)
            for col in origins(width, True):
                if not idle():
                    yield None
                cols = (col + np.arange(SIZE)) % width
                patch = band.values[:, :, cols].astype(np.float32, copy=False)
                if not np.isfinite(patch[-1]).any():
                    continue
                x = encode(patch, base.stamp.date(), DEPTHS[z], band.latitude, band.longitude[cols], stats[z])
                delta, = session.run(None, {"features": x[None]})
                result[:, :, cols] += delta[0, channels] * weight
                total[:, cols] += weight

            # Later patches start at stop. Only the overlapping tail is still mutable.
            n = stop - row
            initial = band.values[-1, :n]
            wet = np.isfinite(initial)
            denom = total[:n]
            if (denom[wet] <= 0).any():
                raise ValueError("Incomplete zlb coverage")
            denom[~wet] = 1
            for plane, lead in zip(result[:, :n], leads, strict=True):
                plane /= denom
                plane *= stats[z][1]
                plane += initial
                finalize(plane, initial, base.grid.variable, self.name, lead)
            yield row, result[:, :n]
            del band, initial, wet
            if stop != height:
                result[:, :-n] = result[:, n:].copy()
                result[:, -n:] = 0
                total[:-n] = total[n:].copy()
                total[-n:] = 0
