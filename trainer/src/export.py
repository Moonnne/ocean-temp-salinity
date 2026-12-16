"""Export a selected pair and verify the logits in ONNX Runtime before publication."""
import argparse
import io
import json

import numpy as np
import onnx
import onnxruntime as ort
import torch

from server.forecasting.models.zlb.features import DEPTHS
from .settings import KEYS, OUT
from .network import ResidualUNet


def export(path, folder):
    frozen = torch.load(path, map_location="cpu", weights_only=True)
    if frozen["format"] != "resunet20-7-inference-v1" or tuple(frozen["depths"]) != DEPTHS:
        raise ValueError("Expected a frozen zlb v1 pair")
    torch.set_num_threads(2)
    x = torch.randn(1, 20, 128, 128, generator=torch.Generator().manual_seed(42))
    artifacts = {}
    for key in KEYS:
        record = frozen["models"][key]
        model = ResidualUNet().eval()
        model.load_state_dict(record["weights"])
        output = io.BytesIO()
        torch.onnx.export(model, x, output, opset_version=18, dynamo=False,
                          input_names=["features"], output_names=["delta"])
        artifact = onnx.load_model_from_string(output.getvalue())
        meta = {k: record[k] for k in ("units", "stats", "epochs")}
        meta.update(dataset=key, method="zlb-v1", depths=DEPTHS)
        onnx.helper.set_model_props(artifact, {"zlb": json.dumps(meta, allow_nan=False)})
        onnx.checker.check_model(artifact)
        payload = artifact.SerializeToString()
        session = ort.InferenceSession(payload, providers=["CPUExecutionProvider"])
        for sample in (x, torch.zeros_like(x)):
            expected = model(sample).detach().numpy()
            actual, = session.run(None, {"features": sample.numpy()})
            print(key, "max abs delta", np.abs(actual - expected).max())
            np.testing.assert_allclose(actual, expected, rtol=2e-4, atol=2e-5, equal_nan=False)
        artifacts[key] = payload
    folder.mkdir(parents=True, exist_ok=True)
    if any((folder / f"{key}.onnx").exists() for key in KEYS):
        raise FileExistsError("Use an empty release directory")
    for key, payload in artifacts.items():
        with (folder / f"{key}.onnx").open("xb") as stream:
            stream.write(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Name of the frozen pair, without .pt")
    args = parser.parse_args()
    if not args.name.replace("-", "").isalnum():
        parser.error("Use letters, numbers and hyphens")
    export(OUT / f"{args.name}.pt", OUT / args.name)


if __name__ == "__main__":
    main()
