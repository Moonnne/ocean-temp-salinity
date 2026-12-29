"""FastAPI application entry point."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from time import monotonic

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse

from server.api.errors import register_error_handlers
from server.api.router import API_PREFIX, router
from server.assistant import upstream
from server.config import ConfigError, startup_settings
from server.dashboard import DashboardServer, router as dashboard_router
from server.datasets import service
from server.datasets.cache import BlockCache
from server.workers import background_tasks


@asynccontextmanager
async def lifespan(app):
    settings = getattr(app.state, "boot_settings", None) or startup_settings()
    app.state.settings = settings
    app.state.upload_slots = asyncio.Semaphore(settings.upload.max_concurrent)
    cache = settings.cache
    service.BLOCKS = BlockCache(cache.min_mib << 20, cache.max_mib << 20, cache.idle_seconds)
    try:
        async with background_tasks(app.state, settings):
            yield
    finally:
        upstream.close()
        service.BLOCKS.clear()


app = FastAPI(
    title="Ocean Temperature and Salinity",
    openapi_url=f"{API_PREFIX}/openapi.json",
    docs_url=None,
    redoc_url=None,
    swagger_ui_oauth2_redirect_url=None,
    lifespan=lifespan,
)
app.state.requests = 0
app.state.last_request = monotonic()


class RequestActivity:
    # Dashboard assets and directory polling do not compete for NetCDF readers.
    lightweight = frozenset(("/", f"{API_PREFIX}/health", f"{API_PREFIX}/forecasts",
                             f"{API_PREFIX}/datasets", f"{API_PREFIX}/datasets/types",
                             f"{API_PREFIX}/openapi.json"))

    metadata_paths = frozenset(f"{API_PREFIX}/datasets/{key}/metadata" for key in service.FIELD_TYPES)

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        lightweight = path in self.lightweight or path == "/dashboard" or path.startswith("/dashboard/")
        if path in self.metadata_paths:
            # The compact directory probe has no selected date or forecast.
            lightweight = scope.get("query_string") == b"include_grid=false"
        if path.startswith(f"{API_PREFIX}/datasets/uploads/"):
            lightweight = True
        if scope["method"] in ("GET", "HEAD") and lightweight:
            return await self.app(scope, receive, send)
        state = scope["app"].state
        state.requests += 1
        try:
            await self.app(scope, receive, send)
        finally:
            state.requests -= 1
            state.last_request = monotonic()


app.add_middleware(RequestActivity)
register_error_handlers(app)
app.include_router(router)
app.include_router(dashboard_router)


@app.get("/", include_in_schema=False)
def homepage(request: Request) -> RedirectResponse:
    return RedirectResponse(request.url_for("dashboard").path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dashboard", action="store_true", help="Build the Vite dashboard after binding")
    options = parser.parse_args()
    try:
        app.state.boot_settings = startup_settings()
    except ConfigError as exc:
        raise SystemExit(str(exc)) from None
    listener = app.state.boot_settings.server
    # Uvicorn only configures its own loggers by default.
    defaults = uvicorn.config.LOGGING_CONFIG
    loggers = dict(defaults["loggers"])
    for name in ("server.workers", "server.forecasting", "server.datasets.sync"):
        loggers[name] = dict(handlers=["default"], level="INFO", propagate=False)
    server_class = DashboardServer if options.build_dashboard else uvicorn.Server
    config = uvicorn.Config(app, host=listener.host, port=listener.port, log_config={**defaults, "loggers": loggers})
    server = server_class(config)
    server.run()
    if not server.started:
        raise SystemExit(1)
