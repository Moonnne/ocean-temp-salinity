"""Save, restore and archive paired checkpoints for the active experiment."""
import argparse
import hashlib
import io
import os

import torch

from .settings import OUT

FORMAT = "resunet-7-v2"
FROZEN = "resunet-7-inference-v2"
KEEP = 5


def slot(folder, epoch):
    return folder / f"pair-{(epoch-1) % KEEP + 1}.pt"


def save(folder, state):
    target = slot(folder, state["epoch"])
    temp = target.with_suffix(".partial")
    with temp.open("wb") as f:
        torch.save(state, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, target)


def resume(folder):
    latest = None
    for i in range(1, KEEP+1):
        p = slot(folder, i)
        if not p.exists():
            continue
        obj = torch.load(p, map_location="cpu", weights_only=True)
        if obj["format"] != FORMAT or slot(folder, obj["epoch"]) != p:
            raise ValueError(f"Invalid checkpoint slot: {p}")
        if latest is None or obj["epoch"] > latest["epoch"]:
            latest = obj
    return latest


def archive(epoch):
    original = slot(OUT, epoch)
    data = original.read_bytes()
    checkpoint = torch.load(io.BytesIO(data), map_location="cpu", weights_only=True)
    if checkpoint["epoch"] != epoch or checkpoint["format"] != FORMAT:
        raise ValueError(f"Slot no longer contains epoch {epoch}")
    target = OUT / f"epoch {epoch}.pt"
    if not target.exists():
        with target.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    if target.read_bytes() != data:
        raise ValueError(f"Different file exists at {target}, left untouched")
    print(f"Verified {target} SHA256={hashlib.sha256(data).hexdigest()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("epochs", nargs="+", type=int)
    for epoch in parser.parse_args().epochs:
        archive(epoch)


if __name__ == "__main__":
    main()
