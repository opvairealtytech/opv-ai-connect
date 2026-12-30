from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api.router import build_router
from app.core.config import Settings
from app.core.exceptions import error_response, http_error, validation_error
from app.core.logging import RequestLog, configure_logging
from app.db.exceptions import DatabaseUnavailableError
from app.db.mongo import MongoDatabase
from app.integrations.otp.factory import build_email_provider, build_sms_provider


async def database_error(request: Request, _exc: Exception) -> JSONResponse:
    _ = _exc
    return error_response(request, 503)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    local = settings.environment in ("development", "testing")

    @asynccontextmanager
    async def lifespan(api: FastAPI) -> AsyncGenerator[None]:
        database: MongoDatabase | None = None
        api.state.mongo_database = None
        try:
            if settings.mongodb_enabled:
                database = MongoDatabase(settings)
                api.state.mongo_database = database
                if not await database.connect():
                    api.state.logger.warning(
                        "MongoDB unavailable; database readiness is unavailable."
                    )
            yield
        finally:
            if database is not None:
                await database.close()

    api = FastAPI(
        title=settings.app_name,
        description=(
            f"Health checks and opt-in passwordless authentication for the "
            f"{settings.app_name} API."
        ),
        version=settings.app_version,
        debug=settings.debug,
        openapi_url="/openapi.json" if local else None,
        lifespan=lifespan,
    )
    api.state.logger = configure_logging(settings.log_level)
    api.state.settings = settings
    api.state.auth_email_provider = build_email_provider(settings)
    api.state.auth_sms_provider = build_sms_provider(settings)
    api.add_exception_handler(HTTPException, http_error)
    api.add_exception_handler(RequestValidationError, validation_error)
    api.add_exception_handler(DatabaseUnavailableError, database_error)
    api.include_router(build_router(settings.api_prefix))
    # Wrap sanitized failures as well as normal responses in the origin policy.
    api.add_middleware(RequestLog)
    api.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "Idempotency-Key",
        ],
        allow_credentials=True,
        expose_headers=["X-Request-ID"],
    )
    return api


if __name__ == "__main__":
    config = Settings()
    uvicorn.run(
        create_app(config),
        host=config.host,
        port=config.port,
        access_log=False,
        log_level=config.log_level.lower(),
    )
