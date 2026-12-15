"""FastAPI application entry point."""

from datetime import UTC, datetime
from pathlib import Path
import asyncio
from contextlib import asynccontextmanager
import logging
from threading import Event
from time import monotonic

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse

from server.api.errors import register_error_handlers
from server.api.router import API_PREFIX, router
from server.config import ConfigError, startup_settings
from server.datasets import service
from server.datasets.cache import BlockCache
from server.datasets.forecast_storage import ensure_forecast_directories
from server.datasets.preprocess import process_pending
from server.datasets.sync import expire_forecasts, synchronize

try:
    listener = startup_settings().server
except ConfigError as exc:
    raise SystemExit(str(exc)) from None


@asynccontextmanager
async def lifespan(app):
    settings = startup_settings()
    cache = settings.cache
    service.BLOCKS = BlockCache(cache.min_mib << 20, cache.max_mib << 20, cache.idle_seconds)
    ensure_forecast_directories()

    async def process(one=False):
        try:
            await asyncio.to_thread(process_pending, one=one)
        except OSError as exc:
            logging.getLogger(__name__).warning("Local preprocessing unavailable: %s", exc)

    async def cleanup():
        try:
            await asyncio.to_thread(expire_forecasts, datetime.now(UTC).date())
        except OSError as exc:
            logging.getLogger(__name__).warning("Forecast cleanup deferred: %s", exc)

    await process()
    await cleanup()
    stop = asyncio.Event()

    async def idle_worker():
        next_cleanup = monotonic() + 3600
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                if monotonic() >= next_cleanup:
                    await cleanup()
                    next_cleanup = monotonic() + 3600
                if app.state.requests == 0 and monotonic() - app.state.last_request >= 5:
                    await process(one=True)

    async def trim_cache():
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=min(5, cache.idle_seconds))
            except TimeoutError:
                service.BLOCKS.trim()

    trimmer = asyncio.create_task(trim_cache())
    worker = asyncio.create_task(idle_worker())
    sync_config = settings.copernicus
    stopping = Event()

    async def sync_worker():
        while not stopping.is_set():
            try:
                await asyncio.to_thread(synchronize, sync_config, stopping=stopping.is_set)
            except Exception as exc:
                logging.getLogger(__name__).warning("Automatic sync unavailable (%s)", type(exc).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=sync_config.check_interval_minutes*60)
            except TimeoutError:
                pass

    sync_task = asyncio.create_task(sync_worker()) if sync_config.auto_sync else None
    try:
        yield
    finally:
        stopping.set()
        stop.set()
        await trimmer
        await worker
        if sync_task is not None:
            await sync_task
        service.BLOCKS.clear()


app = FastAPI(
    title="Ocean Temperature and Salinity",
    openapi_url=f"{API_PREFIX}/openapi.json",
    docs_url=None,
    # redoc_url=None,
    swagger_ui_oauth2_redirect_url=None,
    lifespan=lifespan,
)
app.state.requests = 0
app.state.last_request = monotonic()


class RequestActivity:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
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


@app.get("/api/gui", include_in_schema=False)
def field_map() -> FileResponse:
    return FileResponse(Path(__file__).resolve().parents[1] / "web/field-map.html")


@app.get("/", include_in_schema=False)
def homepage(request: Request) -> RedirectResponse:
    return RedirectResponse(request.url_for("health").path)


if __name__ == "__main__":
    uvicorn.run(app, host=listener.host, port=listener.port)
