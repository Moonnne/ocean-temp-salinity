"""Compare candidate weights on validation dates, or evaluate a frozen pair once on test."""
import argparse
import hashlib
import json
import os

import numpy as np
import torch

from server.forecasting.models.zlb.features import DEPTHS
from . import train as t
from .samples import check_versions, split_dates, verify_data
from .settings import KEYS, WORK, OUT, device_name


def read_epoch(epoch):
    path = OUT / f"epoch {epoch}.pt"
    cp = torch.load(path if path.exists() else t.slot(t.OUT, epoch), map_location="cpu", weights_only=True)
    if cp["epoch"] != epoch or cp["format"] != t.FORMAT or tuple(cp["depths"]) != DEPTHS:
        raise ValueError(f"Requested checkpoint {epoch} unavailable")
    return cp


def candidates(specs):
    groups = [list(map(int, item.split("+"))) for item in specs]
    checkpoints = {i: read_epoch(i) for group in groups for i in group}
    first = next(iter(checkpoints.values()))
    if any(c["signature"] != first["signature"] for c in checkpoints.values()):
        raise ValueError("Cannot mix different training runs")

    def merge(key, group):
        parts = [checkpoints[e]["models"][key] for e in group]
        if any(p["stats"] != parts[0]["stats"] or p["units"] != parts[0]["units"] for p in parts):
            raise ValueError("Incompatible normalization")
        params = {name: torch.stack([p["weights"][name] for p in parts]).mean(0)
                  for name in parts[0]["weights"]}
        return dict(weights=params, epochs=group, units=parts[0]["units"], stats=parts[0]["stats"])
    return {key: [merge(key, group) for group in groups] for key in KEYS}, first["signature"]


def weights_digest(record):
    digest = hashlib.sha256()
    for name, tensor in sorted(record["weights"].items()):
        digest.update(f"{name}:{tensor.dtype}:{tuple(tensor.shape)}".encode())
        digest.update(tensor.contiguous().numpy().tobytes())
    return digest.hexdigest()


def skill(error, baseline):
    if np.ndim(error) == 0:
        return float(100*(1-np.sqrt(error/baseline))) if baseline > 0 else None
    return [skill(a, b) for a, b in zip(error, baseline, strict=True)]


def summary(scores, epochs, origins):
    n, se, base, ae, bias, ab, count = scores.transpose(2, 0, 1)
    if not np.isfinite(scores).all() or not (n > 0).all():
        raise ValueError("Insufficient finite data")
    return dict(epochs=epochs, origins=origins, rmse=np.sqrt(se.sum()/n.sum()),
                persistence=np.sqrt(base.sum()/n.sum()), mae=ae.sum()/n.sum(),
                mae_base=ab.sum()/n.sum(), bias=bias.sum()/n.sum(),
                bydepth=np.sqrt(se.sum(1)/n.sum(1)).tolist(),
                depthskill=skill(se.sum(1), base.sum(1)), gain=skill(se.sum(), base.sum()),
                rmse_d=np.sqrt(se/n).tolist(), mae_d=(ae/n).tolist(), bias_d=(bias/n).tolist(),
                persistence_d=np.sqrt(base/n).tolist(), mae_base_d=(ab/n).tolist(),
                n_d=count.astype(int).tolist(), skill_d=skill(se, base))


@torch.inference_mode()
def score(key, candidates, data, loader, seed):
    device = torch.device(device_name())
    models = []
    for record in candidates:
        model = t.ResidualUNet()
        model.load_state_dict(record["weights"])
        models.append(model.to(device, memory_format=torch.channels_last).eval())
    origins = len(data) - 13
    totals = torch.zeros((len(models), 3, 7, 7), dtype=torch.float64, device=device)
    for i in range(origins):
        for batch in loader.stream(key, data[i:i+14], candidates[0]["stats"], seed+i, 3):
            x, y, w = t.tensors(batch, device)
            scale = torch.as_tensor(batch[4], dtype=torch.float32, device=device)[:, None, None, None]
            base = y*scale
            z = torch.as_tensor(batch[3], device=device)
            for j, model in enumerate(models):
                err = (model(x)-y)*scale
                v = torch.stack([a.sum((-2,-1)) for a in
                                 (w, w*err**2, w*base**2, w*err.abs(), w*err, w*base.abs(), (w > 0).float())], dim=-1)
                totals[j].index_add_(0, z, v.double())
        if (i+1) % 20 == 0:
            print(key, i+1, "/", origins)
    return [summary(s, record["epochs"], origins) for s, record in zip(totals.cpu().numpy(), candidates)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("valid", "freeze", "test"))
    parser.add_argument("name", help="Output basename, no extension")
    parser.add_argument("groups", nargs="*", help="Epoch numbers or groups such as 13+14+15")
    parser.add_argument("--validation-seed", type=int, help="Use a second set of validation crops")
    args = parser.parse_args()
    if args.validation_seed is not None and (args.mode != "valid" or args.validation_seed < 0):
        parser.error("Only validation permits a non-negative custom seed")
    if not args.name.replace("-", "").isalnum():
        parser.error("Use letters, numbers and hyphens")
    path = OUT / f"{args.name}.pt"
    torch.set_num_threads(3)
    if args.mode == "test":
        if args.groups:
            parser.error("Only frozen weights can be tested")
        frozen = torch.load(path, map_location="cpu", weights_only=True)
        if frozen["format"] != "resunet20-7-inference-v1" or tuple(frozen["depths"]) != DEPTHS:
            raise ValueError("Expected frozen weights")
        signature = frozen["signature"]
        records = {key: [frozen["models"][key]] for key in KEYS}
    else:
        if not args.groups:
            parser.error("Provide candidates")
        records, signature = candidates(args.groups)
    data, versions = verify_data(signature, records)
    hashes = {key: [weights_digest(r) for r in records[key]] for key in KEYS}
    if args.mode == "freeze":
        if len(args.groups) != 2:
            parser.error("Pick temperature first, then salinity")
        models = {key: records[key][i] for i, key in enumerate(KEYS)}
        with path.open("xb") as handle:
            torch.save(dict(format="resunet20-7-inference-v1", depths=DEPTHS,
                            signature=signature, models=models,
                            weights_sha256={k: weights_digest(m) for k, m in models.items()}), handle)
            handle.flush()
            os.fsync(handle.fileno())
        print("Saved inference weights", path)
        return
    if args.mode == "test" and "weights_sha256" in frozen:
        if any(frozen["weights_sha256"][k] != hashes[k][0] for k in KEYS):
            raise ValueError("Frozen weights changed")
    WORK.mkdir(parents=True, exist_ok=True)
    output = WORK / f"{args.name}-{args.mode}.json"
    if output.exists():
        raise FileExistsError(output)
    seed = 19000 if args.mode == "test" else (9000 if args.validation_seed is None else args.validation_seed)
    results = dict(split=args.mode, seed=seed, patches_per_origin=48, depths=DEPTHS,
                   evaluation="patches", dates=split_dates(), signature=signature, weights_sha256=hashes)
    with t.PatchLoader(16, min(t.CONFIG.workers, 5)) as loader:
        for key in KEYS:
            results[key] = score(key, records[key], data[key][args.mode], loader, seed)
            for row in results[key]:
                print(key, row["epochs"], "rmse / skill% / mae / bias / surface D7 bias",
                      *[round(x, 6) if x is not None else None for x in (row["rmse"], row["gain"], row["mae"],
                                              row["bias"], row["bias_d"][0][-1])])
    check_versions(versions)
    with output.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(results, f, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
