from fastapi import APIRouter, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from server.api.dependencies import AppSettings
from server.db import DatabaseConfigError, check_connection

router = APIRouter(prefix="/health", tags=["Environment"])


@router.get("")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/database")
def database_health(settings: AppSettings) -> dict[str, str]:
    try:
        check_connection(settings)
    except DatabaseConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="PostgreSQL check failed. Check connectivity, credentials and database name.",
        ) from None
    return {"status": "ok"}
