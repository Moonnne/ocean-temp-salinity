"""FastAPI application entry point."""

from pathlib import Path
import asyncio
from contextlib import asynccontextmanager
import logging
from time import monotonic

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse

from server.api.errors import register_error_handlers
from server.api.router import API_PREFIX, router
from server.config import ConfigError, startup_settings
from server.datasets.preprocess import process_pending

try:
    listener = startup_settings().server
except ConfigError as exc:
    raise SystemExit(str(exc)) from None

@asynccontextmanager
async def lifespan(app):
    async def process(one=False):
        try:
            await asyncio.to_thread(process_pending, one=one)
        except OSError as exc:
            logging.getLogger(__name__).warning("Local preprocessing unavailable: %s", exc)

    await process()
    stop = asyncio.Event()
    async def idle_worker():
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                if app.state.requests == 0 and monotonic() - app.state.last_request >= 5:
                    await process(one=True)

    worker = asyncio.create_task(idle_worker())
    try:
        yield
    finally:
        stop.set()
        await worker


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
