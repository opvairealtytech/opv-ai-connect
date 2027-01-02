"""FastAPI application entrypoint and unified lifecycle."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.repository import ensure_agent_schema
from app.agents.router import agent_router
from app.ai.provider import LLMProvider, build_llm_provider
from app.ai.repository import ensure_ai_schema
from app.ai.router import ai_router
from app.auth.repository import AuthRepository
from app.auth.router import auth_router, health_router
from app.auth.security import CryptoBox
from app.auth.service import AuthError, AuthService
from app.callbacks.repository import ensure_callbacks_schema
from app.callbacks.router import callbacks_router, public_callbacks_router
from app.communication.channel_repository import ensure_communication_schema
from app.communication.channel_router import communication_router
from app.communication.service import (
    CommunicationService,
    build_email_sender,
    build_sms_sender,
)
from app.communication.worker import CommunicationWorker
from app.config import Settings, configure_logging, get_settings
from app.database import MongoDatabase, ensure_auth_schema
from app.knowledge.repository import ensure_knowledge_schema
from app.knowledge.router import knowledge_router
from app.organizations.repository import ensure_organization_schema
from app.organizations.router import organization_router
from app.people.repository import ensure_people_schema
from app.people.router import people_router

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    email_sender_override: object | None = None,
    sms_sender_override: object | None = None,
    ai_provider_override: LLMProvider | None = None,
) -> FastAPI:
    resolved = settings or get_settings()
    configure_logging(resolved.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = resolved
        app.state.mongo_database = None
        app.state.worker_mongo_database = None
        app.state.communication_worker = None
        app.state.ai_provider = None
        app.state.ai_semaphore = asyncio.Semaphore(
            resolved.ai_max_concurrent_executions
        )
        worker_task: asyncio.Task[None] | None = None
        stop_event = asyncio.Event()

        if resolved.mongodb_enabled:
            mongo_db = MongoDatabase(resolved)
            app.state.mongo_database = mongo_db
            await mongo_db.ping()
            await ensure_auth_schema(mongo_db.db)
            await ensure_organization_schema(mongo_db.db)
            await ensure_agent_schema(mongo_db.db)
            await ensure_people_schema(mongo_db.db)
            await ensure_knowledge_schema(mongo_db.db)
            await ensure_callbacks_schema(mongo_db.db)
            await ensure_communication_schema(mongo_db.db)
            await ensure_ai_schema(mongo_db.db)

            if ai_provider_override is not None:
                app.state.ai_provider = ai_provider_override
            else:
                app.state.ai_provider = build_llm_provider(resolved)

            worker_db = mongo_db
            if resolved.auth_worker_mongodb_uri is not None:
                worker_db = MongoDatabase(
                    resolved, uri_override=resolved.auth_worker_mongodb_uri
                )
                app.state.worker_mongo_database = worker_db

            assert resolved.auth_delivery_encryption_key is not None
            crypto = CryptoBox(resolved.auth_delivery_encryption_key.get_secret_value())
            auth_repo = AuthRepository(mongo_db.db)
            comm_service = CommunicationService(
                mongo_db.db,
                crypto,
                max_attempts=resolved.auth_delivery_max_attempts,
            )
            auth_service = AuthService(
                settings=resolved,
                database=mongo_db,
                repo=auth_repo,
                comm=comm_service,
                crypto=crypto,
            )
            email_sender = email_sender_override or build_email_sender(resolved)
            sms_sender = sms_sender_override or build_sms_sender(resolved)
            worker = CommunicationWorker(
                worker_db.db,
                crypto,
                email_sender=email_sender,  # type: ignore[arg-type]
                sms_sender=sms_sender,  # type: ignore[arg-type]
                support_email=resolved.transactional_support_email,
                email_provider_name=resolved.auth_email_provider,
                sms_provider_name=resolved.auth_sms_provider,
                poll_interval_seconds=resolved.auth_delivery_poll_interval_seconds,
            )
            app.state.auth_repo = auth_repo
            app.state.auth_service = auth_service
            app.state.communication_worker = worker
            app.state.email_sender = email_sender
            app.state.sms_sender = sms_sender

            if resolved.communication_worker_enabled:
                worker_task = asyncio.create_task(worker.run_forever(stop_event))

        try:
            yield
        finally:
            if worker_task is not None:
                stop_event.set()
                worker_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await worker_task
            if app.state.ai_provider is not None:
                await app.state.ai_provider.close()
            if app.state.worker_mongo_database is not None:
                await app.state.worker_mongo_database.close()
            if app.state.mongo_database is not None:
                await app.state.mongo_database.close()

    app = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "X-Registration-Token",
            "Idempotency-Key",
        ],
    )

    @app.exception_handler(AuthError)
    async def _auth_error_handler(_: Request, exc: AuthError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
        )

    app.include_router(health_router, prefix=resolved.api_prefix)
    app.include_router(auth_router, prefix=resolved.api_prefix)
    app.include_router(organization_router, prefix=resolved.api_prefix)
    app.include_router(agent_router, prefix=resolved.api_prefix)
    app.include_router(people_router, prefix=resolved.api_prefix)
    app.include_router(knowledge_router, prefix=resolved.api_prefix)
    app.include_router(callbacks_router, prefix=resolved.api_prefix)
    app.include_router(public_callbacks_router, prefix=resolved.api_prefix)
    app.include_router(communication_router, prefix=resolved.api_prefix)
    app.include_router(ai_router, prefix=resolved.api_prefix)
    return app
