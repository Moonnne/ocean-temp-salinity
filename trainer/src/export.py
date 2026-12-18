"""Export a selected pair and verify the logits in ONNX Runtime before publication."""
import argparse
import hashlib
import io
import json

import numpy as np
import onnx
import onnxruntime as ort
import torch

from server.forecasting.models import MODEL_ID, MODELS
from server.forecasting.models.inference import METADATA_KEY
from server.forecasting.models.features import DEPTHS
from .assess import weights_digest
from .checkpoints import FROZEN
from .settings import CONFIG, KEYS, OUT
from .network import ResidualUNet


def export(path, folder, method):
    if not MODEL_ID.fullmatch(method):
        raise ValueError("Invalid model ID")
    if method in MODELS:
        raise ValueError("Select an unpublished version to avoid reusing a registered model ID")
    frozen = torch.load(path, map_location="cpu", weights_only=True)
    if frozen["format"] != FROZEN or tuple(frozen["depths"]) != DEPTHS:
        raise ValueError("Expected a frozen model pair")
    torch.set_num_threads(2)
    channels = frozen["signature"]["channels"]
    x = torch.randn(1, channels, 128, 128, generator=torch.Generator().manual_seed(42))
    artifacts = {}
    for key in KEYS:
        record = frozen["models"][key]
        if weights_digest(record) != frozen["weights_sha256"][key]:
            raise ValueError("Frozen weights changed")
        model = ResidualUNet(channels).eval()
        model.load_state_dict(record["weights"])
        output = io.BytesIO()
        torch.onnx.export(model, x, output, opset_version=18, dynamo=False,
                          input_names=["features"], output_names=["delta"])
        artifact = onnx.load_model_from_string(output.getvalue())
        meta = {k: record[k] for k in ("units", "stats", "epochs")}
        meta.update(dataset=key, method=method, depths=DEPTHS)
        meta.update(channels=channels, experiment=frozen["signature"]["experiment"])
        onnx.helper.set_model_props(artifact, {METADATA_KEY: json.dumps(meta, allow_nan=False)})
        onnx.checker.check_model(artifact)
        payload = artifact.SerializeToString()
        session = ort.InferenceSession(payload, providers=["CPUExecutionProvider"])
        for sample in (x, torch.zeros_like(x)):
            expected = model(sample).detach().numpy()
            actual, = session.run(None, {"features": sample.numpy()})
            print(key, "max abs delta", np.abs(actual - expected).max())
            np.testing.assert_allclose(actual, expected, rtol=2e-4, atol=2e-5, equal_nan=False)
        artifacts[key] = payload
    manifest = dict(method=method, signature=frozen["signature"], depths=DEPTHS,
                    frozen_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), models={})
    for key, payload in artifacts.items():
        record = frozen["models"][key]
        manifest["models"][key] = dict(sha256=hashlib.sha256(payload).hexdigest(),
                                       units=record["units"], epochs=record["epochs"])
    folder.mkdir(parents=True, exist_ok=False)
    for key, payload in artifacts.items():
        with (folder / f"{key}.onnx").open("xb") as stream:
            stream.write(payload)
    with (folder / "manifest.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(manifest, stream, indent=2, allow_nan=False)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Name of the frozen pair, without .pt")
    parser.add_argument("--model-id", default=CONFIG.run, help="New release ID (defaults to run)")
    args = parser.parse_args()
    if not args.name.replace("-", "").isalnum():
        parser.error("Use letters, numbers and hyphens")
    export(OUT / f"{args.name}.pt", OUT / args.model_id, args.model_id)


if __name__ == "__main__":
    main()
