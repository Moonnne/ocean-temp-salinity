"""Discover packaged releases only. ONNX sessions are created on first use."""
import json
import logging
from pathlib import Path
import re

from .inference import PARTNER, PairedOnnxModel


RELEASES = Path(__file__).resolve().parent / "releases"
MODEL_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def discover(root: Path):
    models = {}
    for manifest in sorted(root.glob("*/manifest.json")):
        folder = manifest.parent
        if not MODEL_ID.fullmatch(folder.name) or manifest.resolve() != manifest.absolute():
            continue
        try:
            record = json.loads(manifest.read_text(encoding="utf-8"))
            if record["method"] != folder.name or set(record["models"]) != set(PARTNER):
                raise ValueError("Invalid release identity")
            for key in PARTNER:
                asset = folder / f"{key}.onnx"
                if not asset.is_file() or asset.resolve() != asset.absolute():
                    raise ValueError("Missing or external model asset")
        except (KeyError, OSError, TypeError, ValueError):
            logging.getLogger(__name__).warning("Ignoring invalid model release %s", folder.name)
            continue
        models[folder.name] = PairedOnnxModel(folder)
    return models


MODELS = discover(RELEASES)
