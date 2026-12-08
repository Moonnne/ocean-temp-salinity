from fastapi import APIRouter, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from server.api.dependencies import AppSettings
from server.api.responses import ApiResponse, success
from server.config import ConfigError, get_settings
from server.db import DatabaseConfigError, check_connection, check_test_record

router = APIRouter(tags=["Environment"])


@router.get("/status")
def status() -> ApiResponse[dict[str, str | None]]:
    try:
        database_ok = check_test_record(get_settings())
    except (ConfigError, DatabaseConfigError, SQLAlchemyError):
        database_ok = "Fail"
    return success({"fastapi": "Success", "database": database_ok})


@router.get("/health")
def health() -> ApiResponse[dict[str, str]]:
    return success({"status": "ok"})


@router.get("/health/database", responses={503: {"model": ApiResponse[None]}})
def database_health(settings: AppSettings) -> ApiResponse[dict[str, str]]:
    try:
        check_connection(settings)
    except DatabaseConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="PostgreSQL check failed. Check connectivity, credentials and database name.",
        ) from None
    return success({"status": "ok"})
