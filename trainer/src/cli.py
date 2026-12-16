"""Install dependencies only in trainer/.venv and only for the requested action."""
from importlib import import_module, invalidate_caches
import os
from pathlib import Path
import subprocess
import sys

from . import ROOT, TEMPLATES

COMMANDS = {
    "backtest": "backtest", "train": "train", "download": "download",
    "assess": "assess", "archive": "checkpoints", "export": "export",
}


def initialize_config(folder):
    for name in ("config", "control"):
        target = folder / f"{name}.yaml"
        if not target.exists():
            defaults = (TEMPLATES / f"{name}.example.yaml").read_bytes()
            with target.open("xb") as stream:
                stream.write(defaults)


def main():
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve() or sys.version_info[:2] != (3, 12):
        raise SystemExit("Use trainer/train.cmd or trainer/train.sh with Python 3.12")
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print("train [init|download|train|archive|assess|backtest|export] [args...] (default: train)")
        return
    action = args.pop(0) if args and not args[0].startswith("-") else "train"
    if action not in (*COMMANDS, "init"):
        raise SystemExit(f"Unknown action: {action}")
    initialize_config(ROOT)
    if action == "init":
        print("Ready:", ROOT / "config.yaml", ROOT / "control.yaml")
        return
    cmd = ["uv", "pip", "install", "--python", sys.executable, "-c", "requirements.lock"]
    if action in ("download", "backtest"):
        cmd.extend(["-r", "requirements.txt", "tqdm"])
    else:
        cmd.extend(["-r", "trainer/requirements.txt", "--torch-backend", os.getenv("UV_TORCH_BACKEND", "auto")])
    subprocess.run(cmd, cwd=ROOT.parent, check=True)
    subprocess.run(["uv", "pip", "check", "--python", sys.executable], cwd=ROOT.parent, check=True)
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[name] = "1"
    os.chdir(ROOT.parent)
    # Delay optional imports until installation completes. Spawned workers skip main.
    invalidate_caches()
    sys.argv[1:] = args
    import_module(f".{COMMANDS[action]}", __package__).main()


if __name__ == "__main__":
    main()
