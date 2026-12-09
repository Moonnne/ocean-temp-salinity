"""FastAPI application entry point."""

from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse

from server.api.errors import register_error_handlers
from server.api.router import API_PREFIX, router
from server.config import ConfigError, startup_settings

try:
    listener = startup_settings().server
except ConfigError as exc:
    raise SystemExit(str(exc)) from None

app = FastAPI(
    title="Ocean Temperature and Salinity",
    openapi_url=f"{API_PREFIX}/openapi.json",
    docs_url=None,
    # redoc_url=None,
    swagger_ui_oauth2_redirect_url=None,
)
register_error_handlers(app)
app.include_router(router)


@app.get("/api/gui", include_in_schema=False)
def salinity_map() -> FileResponse:
    return FileResponse(Path(__file__).resolve().parents[1] / "web/salinity-map.html")


@app.get("/", include_in_schema=False)
def homepage(request: Request) -> RedirectResponse:
    return RedirectResponse(request.url_for("health").path)


if __name__ == "__main__":
    uvicorn.run(app, host=listener.host, port=listener.port)
