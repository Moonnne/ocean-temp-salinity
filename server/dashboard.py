"""Serve the compiled dashboard under its own prefix, independently of the data API."""

import asyncio
import logging
from pathlib import Path
import shutil
import subprocess

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import uvicorn


WEB = Path(__file__).resolve().parents[1] / "web"
DIST = WEB / "dist"
files = StaticFiles(directory=DIST, check_dir=False)
router = APIRouter(include_in_schema=False)
log = logging.getLogger("uvicorn.error")


@router.api_route("/dashboard", methods=["GET", "HEAD"])
@router.api_route("/dashboard/{path:path}", methods=["GET", "HEAD"])
async def dashboard(request: Request):
    path = request.path_params.get("path", "")
    state = getattr(request.app.state, "dashboard", None)
    entry = path in ("", "index.html")
    if state == "building" and entry:
        return HTMLResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="refresh" content="2"><title>海洋温盐场监测与预测</title>'
            '<style>body{margin:0;background:#061624;color:#e3f9ff;display:grid;'
            'place-items:center;min-height:100vh;font:16px system-ui}</style>'
            '<body><main>正在构建地图，完成后自动打开…</main></body></html>',
            status_code=503, headers={"Cache-Control": "no-store", "Retry-After": "2"},
        )
    if state == "failed" or (entry and state is None and not (DIST / "index.html").is_file()):
        return HTMLResponse("地图尚未构建成功，请检查启动日志。", status_code=503,
                            headers={"Cache-Control": "no-store"})
    if not entry and not (path.startswith(("assets/", "osm/")) or path == "countries-10m.json.gz"):
        raise HTTPException(404)
    response = await files.get_response("index.html" if entry else path, request.scope)
    if path.startswith("assets/") and path != "assets/NOTICE.txt":
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        response.headers["Cache-Control"] = "no-cache"
    return response


def build_dashboard():
    node = shutil.which("node")
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not node or not npm:
        if (DIST / "index.html").is_file() and (DIST / "assets").is_dir():
            log.info("Dashboard: Node.js/npm unavailable, serving the prebuilt web/dist.")
            return
        raise RuntimeError("Install Node.js 22.12+ with npm or supply a prebuilt web/dist.")
    version = subprocess.check_output([node, "--version"], text=True).strip()
    if tuple(map(int, version.lstrip("v").split(".")[:2])) < (22, 12):
        raise RuntimeError(f"Node.js 22.12+ required, found {version}.")
    log.info("Dashboard: Node.js %s, checking frontend dependencies...", version)
    # Reconcile the installed tree with the lockfile, keeping warm installs offline when possible.
    subprocess.run([npm, "install", "--include=dev", "--prefer-offline", "--no-save",
                    "--no-audit", "--no-fund"], cwd=WEB, check=True)
    subprocess.run([npm, "run", "build"], cwd=WEB, check=True)
    if not (DIST / "index.html").is_file():
        raise RuntimeError("Vite did not generate web/dist/index.html.")
    if not (DIST / "osm/index.json").is_file():
        log.warning("Dashboard: local OSM tiles unavailable, using Natural Earth.")


class DashboardServer(uvicorn.Server):
    """Run the one-shot build only after Uvicorn has successfully bound its socket."""

    async def main_loop(self):
        async def prepare():
            try:
                await asyncio.to_thread(build_dashboard)
            except (OSError, subprocess.CalledProcessError, RuntimeError, ValueError) as exc:
                self.config.app.state.dashboard = "failed"
                log.error("Dashboard build failed: %s. The data API remains available.", exc)
            else:
                self.config.app.state.dashboard = "ready"
                log.info("Dashboard ready: http://%s:%s/dashboard", self.config.host, self.config.port)

        self.config.app.state.dashboard = "building"
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(prepare())
            await super().main_loop()
