from fastapi import APIRouter

from server.api import datasets, health
from server.api.responses import ApiResponse

API_PREFIX = "/api/v1"

router = APIRouter(
    prefix=API_PREFIX,
    responses={422: {"model": ApiResponse[None]}, 500: {"model": ApiResponse[None]}},
)
router.include_router(health.router)
router.include_router(datasets.router)
