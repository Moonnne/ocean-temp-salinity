"""FastAPI application entry point."""

import uvicorn
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from server.api.router import router
from server.config import ConfigError, get_settings, startup_settings
from server.db import DatabaseConfigError, connect_database

try:
    listener = startup_settings().server
except ConfigError as exc:
    raise SystemExit(str(exc)) from None

app = FastAPI(title="Ocean Temperature and Salinity")
app.include_router(router)


@app.get("/", tags=["Environment"])
def status() -> dict[str, str]:
    try:
        with connect_database(get_settings()) as connection:
            name = connection.execute(text("SELECT name FROM test_table WHERE id = 1")).scalar_one_or_none()
        database_ok = name == "success"
    except (ConfigError, DatabaseConfigError, SQLAlchemyError):
        database_ok = False
    return {"fastapi": "Success", "database": "Success" if database_ok else "Fail"}


if __name__ == "__main__":
    uvicorn.run(app, host=listener.host, port=listener.port)
