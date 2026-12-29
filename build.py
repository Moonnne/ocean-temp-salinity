"""Build portable OTSFP releases in build/ from a Git checkout.

Build machine: Git, uv, Node.js 22.12+ and npm. Select targets explicitly:
    uv run --python 3.12 build.py --target windows
    uv run --python 3.12 build.py --target linux linux-arm64 --version v1.0.0

Publish only the archives and SHA-256 files. Extract into a writable location,
optionally supply data/ and config.yaml alongside start.cmd or start.sh, then
run the launcher. Windows needs the x64 VC++ runtime. Linux targets glibc 2.28+.
"""

import argparse
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "build"
CACHE = OUTPUT / ".cache"
WEB = ROOT / "web"

# Astral python-build-standalone install_only_stripped, pinned against release SHA256SUMS.
PYTHON = "3.12.13"
RELEASE = "20260504"
TARGETS = {
    "windows": ("x86_64-pc-windows-msvc", "x86_64-pc-windows-msvc",
                "35804c0ca7fb01987d4754d66e7621d19b0a8fb39b6812e112fb41ec243113e7"),
    "linux": ("x86_64-unknown-linux-gnu", "x86_64-manylinux_2_28",
              "58628e095a29dd038d6c005b8ad251dd8c6b29d33731c280b4cd786f8d2b3e22"),
    "linux-arm64": ("aarch64-unknown-linux-gnu", "aarch64-manylinux_2_28",
                    "ac4eaf4f0bdab9972a4734d1c11919962df0aabc92868b42b095d650fb585c14"),
}

WINDOWS = r"""@echo off
setlocal
cd /d "%~dp0" || exit /b 1
".\runtime\python.exe" -E -s -B -m server.main
exit /b %errorlevel%
"""
LINUX = """#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ./runtime/bin/python3.12 -E -s -B -m server.main
"""


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def runtime(target):
    triple, _, checksum = TARGETS[target]
    name = f"cpython-{PYTHON}+{RELEASE}-{triple}-install_only_stripped.tar.gz"
    path = CACHE / name
    if path.is_file() and digest(path) == checksum:
        return path
    url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}/"
    print(f"Downloading {name}", flush=True)
    with urlopen(url + name.replace("+", "%2B"), timeout=90) as src:
        with tempfile.NamedTemporaryFile(dir=CACHE, delete=False, suffix=".part") as out:
            shutil.copyfileobj(src, out)
    tmp = Path(out.name)
    if digest(tmp) != checksum:
        raise ValueError(f"Python SHA-256 mismatch: {name}")
    tmp.replace(path)
    return path


def dependencies(target):
    # Separate uv targets by lock, Python and platform. Never copy the development venv.
    key = hashlib.sha256((ROOT / "requirements.txt").read_bytes() + b"\0" +
                         (ROOT / "requirements.lock").read_bytes()).hexdigest()[:16]
    site = CACHE / f"{target}-{PYTHON}-{key}"
    subprocess.run([
        "uv", "pip", "install", "--target", str(site), "--python-version", PYTHON,
        "--python-platform", TARGETS[target][1], "--only-binary", ":all:",
        "--no-progress", "-r", "requirements.txt", "-c", "requirements.lock",
    ], cwd=ROOT, check=True)
    return site


def dashboard():
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("Install Node.js 22.12+ and npm on the build machine")
    if not (WEB / "node_modules").exists():
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=WEB, check=True)
    # The existing release task builds in an isolated directory, checks all chunks and maps,
    # and reports the verified path. Never package the development web/dist directory.
    folder = None
    with subprocess.Popen([npm, "run", "release"], cwd=WEB, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace") as proc:
        for line in proc.stdout:
            print(line, end="", flush=True)
            if line.startswith("Verified dashboard ("):
                folder = (WEB / line.strip().split("): ", 1)[1]).resolve()
    if proc.returncode or not folder or folder.parent != (WEB / ".tmp").resolve():
        raise RuntimeError("Dashboard release failed or returned an invalid output directory")
    return folder


def files(base):
    for path in sorted(base.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path}")
        if path.is_file():
            yield path, path.relative_to(base)


def business_files(dist):
    # Only tracked backend code and known business resources may enter a public release.
    names = subprocess.check_output(["git", "ls-files", "-z", "--", "server"], cwd=ROOT)
    resources = {"server/config.example.yaml", "server/assistant/prompts.yaml",
                 "server/assistant/regions.json"}
    for name in names.decode("utf-8").split("\0"):
        if name == "server/forecasting/evaluation.py":
            continue
        model = name.startswith("server/forecasting/models/releases/") and name.endswith(
            (".onnx", "/manifest.json"))
        if name.endswith(".py") or name in resources or model:
            path = ROOT / name
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"Missing or linked server file: {name}")
            yield path, name
    for path, rel in files(dist):
        if rel.as_posix() in {"index.html", "land-10m.json.gz"} or (
            rel.parts[0] == "assets" and path.suffix != ".map"
        ) or (rel.parts[0] == "osm" and (rel.name == "index.json" or rel.name.endswith(".bin.gz"))):
            yield path, "web/dist/" + rel.as_posix()


def runtime_file(name):
    if name.startswith("bin/"):
        return name == "bin/python3.12"
    if name.startswith("lib/") and not name.startswith(("lib/python3.12/", "lib/libpython")):
        return False
    if name.startswith(("include/", "libs/", "Scripts/", "share/", "tcl/",
                        "lib/python3.12/lib-dynload/_tkinter", "DLLs/tcl", "DLLs/tk", "DLLs/_test", "DLLs/_tkinter",
                        "DLLs/_ctypes_test", "lib/python3.12/config-")) or name == "pythonw.exe" or name.endswith(".bat"):
        return False
    return not {"site-packages", "ensurepip", "idlelib", "venv", "tkinter", "test", "turtledemo",
                "__pycache__"}.intersection(name.split("/"))


def package(target, version, dist):
    windows = target == "windows"
    label = target if target.endswith("-arm64") else target + "-x64"
    prefix = f"otsfp-{version}-{label}"
    archive = OUTPUT / (prefix + (".zip" if windows else ".tar.gz"))
    print(f"Building {archive.name}", flush=True)
    python = runtime(target)
    site = dependencies(target)
    lib = "Lib" if windows else "lib/python3.12"
    with tempfile.NamedTemporaryFile(dir=CACHE, suffix=".part", delete=False) as tmp:
        stage = Path(tmp.name)
    writer = (zipfile.ZipFile(stage, "w", zipfile.ZIP_DEFLATED, compresslevel=5) if windows
              else tarfile.open(stage, "w:gz", compresslevel=5))
    required = {"runtime/python.exe" if windows else "runtime/bin/python3.12",
                "server/main.py", "server/config.example.yaml", "server/assistant/prompts.yaml",
                "server/assistant/regions.json", "web/dist/index.html", "web/dist/assets/NOTICE.txt",
                "web/dist/land-10m.json.gz", f"runtime/{lib}/site-packages/fastapi/__init__.py"}
    with writer as out:
        def add(name, stream, size, mode=0o644):
            required.discard(name)
            full = prefix + "/" + name
            if windows:
                with out.open(full, "w") as dest:
                    shutil.copyfileobj(stream, dest)
            else:
                entry = tarfile.TarInfo(full)
                entry.size, entry.mode = size, mode
                out.addfile(entry, stream)

        start = (WINDOWS if windows else LINUX).encode()
        add("start.cmd" if windows else "start.sh", io.BytesIO(start), len(start), 0o755)
        # Copy the original executable and libraries directly, preserving Linux permissions
        # even when cross-building on Windows. No extraction to the build host.
        with tarfile.open(python, "r|gz") as src:
            for item in src:
                name = item.name.removeprefix("python/")
                if item.isfile() and runtime_file(name):
                    with src.extractfile(item) as stream:
                        add("runtime/" + name, stream, item.size, item.mode & 0o755)
        for path, rel in files(site):
            if (rel.parts[0] in {"bin", "Scripts", "include", ".lock"} or
                    {"tests", "__pycache__"}.intersection(rel.parts) or
                    rel.as_posix().startswith("onnxruntime/datasets/") or
                    path.suffix in {".pyc", ".pyo", ".pyi", ".pxd", ".pxi", ".pyx", ".c", ".cc",
                                    ".h", ".hpp", ".lib", ".a"}):
                continue
            with path.open("rb") as stream:
                add(f"runtime/{lib}/site-packages/{rel.as_posix()}", stream, path.stat().st_size)
        for path, name in business_files(dist):
            with path.open("rb") as stream:
                add(name, stream, path.stat().st_size)
    if required:
        raise RuntimeError(f"Missing runtime assets: {sorted(required)}")
    checksum = digest(stage)
    stage.replace(archive)
    archive.with_name(archive.name + ".sha256").write_text(
        f"{checksum}  {archive.name}\n", encoding="utf-8", newline="\n")
    print(f"Ready: {archive} ({archive.stat().st_size / 2**20:.1f} MiB)", flush=True)


def main():
    sys.stdout.reconfigure(errors="replace")  # Vite emits Unicode even on redirected Windows consoles.
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", action="extend", nargs="+", choices=TARGETS, required=True,
                        help="One or more target systems. Windows and Linux default to x64.")
    parser.add_argument("--version", help="Release label (defaults to current Git short SHA)")
    args = parser.parse_args()
    version = args.version or subprocess.check_output(
        ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,63}", version):
        parser.error("Invalid release label")
    CACHE.mkdir(parents=True, exist_ok=True)
    dist = dashboard()
    for target in dict.fromkeys(args.target):
        package(target, version, dist)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        raise SystemExit(f"Build failed: {exc}") from None
