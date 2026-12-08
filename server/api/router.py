from fastapi import APIRouter

from server.api import health

router = APIRouter(prefix="/api")
router.include_router(health.router)
