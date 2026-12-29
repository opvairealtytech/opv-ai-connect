from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.db.mongo import MongoDatabase

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("")
async def health() -> dict[str, Literal["ok"]]:
    """Report application health without checking dependencies."""
    return {"status": "ok"}


@router.get("/live")
async def live() -> dict[str, Literal["alive"]]:
    """Confirm that the process can serve requests."""
    return {"status": "alive"}


@router.get(
    "/database",
    response_model=dict[str, Literal["connected"]],
    responses={
        503: {
            "description": "Database unavailable",
            "model": dict[str, Literal["disabled", "unavailable"]],
        }
    },
)
async def database_health(request: Request) -> JSONResponse:
    """Check database readiness using a bounded ping."""
    if not request.app.state.settings.mongodb_enabled:
        return JSONResponse(status_code=503, content={"status": "disabled"})
    database: MongoDatabase | None = request.app.state.mongo_database
    if database is not None and await database.ping():
        return JSONResponse(status_code=200, content={"status": "connected"})
    return JSONResponse(status_code=503, content={"status": "unavailable"})
