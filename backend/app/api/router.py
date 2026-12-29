from fastapi import APIRouter

from app.api.v1 import router as v1


def build_router(prefix: str) -> APIRouter:
    router = APIRouter()
    router.include_router(v1.router, prefix=prefix)
    return router
