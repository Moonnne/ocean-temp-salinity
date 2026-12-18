"""CPU prediction on overlapping native-grid patches, resumable between patches."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

import numpy as np

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.forecasting.contract import finalize
from server.forecasting.repository import frame_on, history_for, read_band
from .features import DEPTHS, SIZE, encode, masked_history


METADATA_KEY = "forecast_model"
PARTNER = {"global-temperature": "global-salinity", "global-salinity": "global-temperature"}


@lru_cache(maxsize=2)
def load_model(release: Path, key: str):
    import onnxruntime as ort

    path = release / f"{key}.onnx"
    if key not in PARTNER or path.resolve() != path.absolute():
        raise ValueError("Invalid model asset")
    manifest = json.loads(path.with_name("manifest.json").read_text(encoding="utf-8"))
    record = manifest["models"][key]
    payload = path.read_bytes()
    signature = manifest["signature"]
    if (manifest["method"] != release.name or tuple(manifest["depths"]) != DEPTHS
            or signature["channels"] != 34 or signature["size"] != SIZE
            or not signature["experiment"]["joint"] or signature["experiment"]["auxiliary"]
            or hashlib.sha256(payload).hexdigest() != record["sha256"]):
        raise ValueError("Unexpected model release or SHA-256")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(payload, options, providers=["CPUExecutionProvider"])
    meta = json.loads(session.get_modelmeta().custom_metadata_map[METADATA_KEY])
    if (meta["dataset"] != key or meta["method"] != release.name or tuple(meta["depths"]) != DEPTHS
            or meta["units"] not in FIELD_TYPES[key].units or meta["units"] != record["units"]
            or meta["epochs"] != record["epochs"] or meta["channels"] != 34
            or meta["experiment"] != signature["experiment"]
            or session.get_inputs()[0].shape != [1, 34, SIZE, SIZE]
            or session.get_outputs()[0].shape != [1, 7, SIZE, SIZE]
            or set(meta["stats"]) != set(PARTNER)):
        raise ValueError("Unexpected model metadata")
    for stats in meta["stats"].values():
        values = np.asarray(stats, dtype=float)
        if values.shape != (len(DEPTHS), 2) or not np.isfinite(values).all() or (values[:, 1] <= 0).any():
            raise ValueError("Invalid model normalization")
    return session, meta["stats"]


def origins(length, periodic):
    # Evenly distribute the overlap. Latitude ends exactly at the poles of the grid.
    stride = 96
    span = length if periodic else length - SIZE
    count = (span + stride - 1) // stride
    return np.linspace(0, span, count + 1, dtype=int)[:count + int(not periodic)]


class PairedOnnxModel:
    """Seven-day forecast from aligned temperature and salinity grids."""

    history_days = 7
    depths = DEPTHS

    def __init__(self, release: Path):
        self.release = release
        self.name = release.name

    @staticmethod
    def inputs(key):
        return (key, PARTNER[key])

    def history(self, base, allowed=None):
        """Keep the target last for publication. Never mix distinct run times."""
        other = frame_on(PARTNER[base.grid.dataset_id], base.stamp.date(),
                         root=base.grid.path.parent.parent, allowed=allowed)
        paired = history_for(other, self.history_days, allowed) if other and other.stamp == base.stamp else []
        return paired + history_for(base, self.history_days, allowed)

    @staticmethod
    def working_bytes(frames, count):
        """Conservative estimate for the stack, overlap buffers and single-plane read."""
        h, w = frames[-1].grid.shape
        item = max(f.grid.itemsize for f in frames)
        # At peak, read_band holds one history and the second stack plus its original rows.
        return max(h * w, SIZE * w * (len(frames) + 7 + count + 3)) * item + (12 << 20)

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
        other = PARTNER[key]
        context, target = frames[:-self.history_days], frames[-self.history_days:]
        if (len(context) != self.history_days or len(target) != self.history_days
                or any(a.grid.dataset_id != other or b.grid.dataset_id != key or a.stamp != b.stamp
                       for a, b in zip(context, target))):
            raise ValueError("Missing or unaligned temperature and salinity history")
        height, width = base.grid.shape
        if min(height, width) < SIZE:
            raise ValueError("Grid smaller than a model patch")
        z = service.layer_index(DEPTHS, depth)
        session, stats = load_model(self.release, key)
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
            band = read_band(target, depth, rows)
            companion = read_band(context, depth, rows)
            if len(band.values) != self.history_days or len(companion.values) != self.history_days:
                raise ValueError("Missing model history")
            if result is None:
                result = np.zeros((len(leads), SIZE, width), dtype=band.values.dtype)
            for col in origins(width, True):
                if not idle():
                    yield None
                cols = (col + np.arange(SIZE)) % width
                patch = band.values[:, :, cols].astype(np.float32, copy=False)
                if not np.isfinite(patch[-1]).any():
                    continue
                primary = encode(patch, base.stamp.date(), DEPTHS[z], band.latitude, band.longitude[cols], stats[key][z])
                side = companion.values[:, :, cols].astype(np.float32, copy=False)
                x = np.concatenate((primary, *masked_history(side, stats[other][z])))
                delta, = session.run(None, {"features": x[None]})
                result[:, :, cols] += delta[0, channels] * weight
                total[:, cols] += weight

            # Later patches start at stop. Only the overlapping tail is still mutable.
            n = stop - row
            initial = band.values[-1, :n]
            wet = np.isfinite(initial)
            denom = total[:n]
            if (denom[wet] <= 0).any():
                raise ValueError("Incomplete model coverage")
            denom[~wet] = 1
            for plane, lead in zip(result[:, :n], leads, strict=True):
                plane /= denom
                plane *= stats[key][z][1]
                plane += initial
                finalize(plane, initial, base.grid.variable, self.name, lead)
            yield row, result[:, :n]
            del band, companion, initial, wet
            if stop != height:
                result[:, :-n] = result[:, n:].copy()
                result[:, -n:] = 0
                total[:-n] = total[n:].copy()
                total[-n:] = 0
