from fastapi import APIRouter

from server.api import assistant, datasets, health, uploads
from server.api.responses import errors

API_PREFIX = "/api/v1"

router = APIRouter(
    prefix=API_PREFIX,
    responses=errors(422, 500),
)
router.include_router(health.router)
router.include_router(datasets.router)
router.include_router(uploads.router)
router.include_router(assistant.router)
