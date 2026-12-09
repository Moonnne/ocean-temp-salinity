from fastapi import APIRouter, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from server.api.dependencies import AppSettings
from server.api.responses import ApiResponse, success
from server.db import DatabaseConfigError, check_connection

router = APIRouter(tags=["Environment"])


@router.get("/health", responses={503: {"model": ApiResponse[None]}})
def health(settings: AppSettings) -> ApiResponse[dict[str, str]]:
    """Check PostgreSQL availability with SELECT 1."""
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
