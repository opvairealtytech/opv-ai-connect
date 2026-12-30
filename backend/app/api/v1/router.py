from fastapi import APIRouter
from pydantic import BaseModel

from app.api.v1 import (
    agents,
    auth,
    health,
    organization_members,
    organizations,
    webhooks,
)

router = APIRouter()
router.include_router(health.router)


class ErrorDetails(BaseModel):
    status: int
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetails


for group in (
    auth.router,
    organizations.router,
    organization_members.router,
    agents.router,
    webhooks.router,
):
    router.include_router(
        group,
        responses={
            code: {"model": ErrorResponse}
            for code in (400, 401, 403, 404, 409, 422, 429, 500, 503)
        },
    )
