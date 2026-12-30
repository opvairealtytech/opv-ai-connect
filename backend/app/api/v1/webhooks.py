from datetime import datetime
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from app.core.config import Settings
from app.db.mongo import MongoDatabase
from app.db.repository import Database
from app.integrations.resend_webhooks import (
    EVENT_RANK,
    EVENT_STATUS,
    InvalidWebhook,
    ProviderEventOutcome,
    parse_resend_event,
    verify_resend_signature,
)
from app.modules.auth.delivery_outbox import AuthOtpDeliveryOutboxRepository
from app.modules.communication.metrics import CommunicationMetrics
from app.modules.notifications.repository import NotificationRepository

router = APIRouter(prefix="/webhooks", tags=["Provider webhooks"])

_STATUS_METRIC = {
    "delivered": "delivery",
    "delayed": "delayed",
    "bounced": "bounce",
    "complained": "complaint",
    "failed": "failure",
    "accepted": "acceptance",
}


async def _read_bounded_body(request: Request, max_bytes: int) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(status_code=413, detail="Request body too large")
        except ValueError:
            raise HTTPException(status_code=400, detail="Malformed request") from None
    chunks = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        chunks.extend(chunk)
        if len(chunks) > max_bytes:
            raise HTTPException(status_code=413, detail="Request body too large")
    return bytes(chunks)


@router.post("/resend", status_code=200)
async def resend_webhook(request: Request) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    secret = settings.resend_webhook_secret
    if secret is None:
        raise HTTPException(
            status_code=503, detail="Webhook provider is not configured"
        )
    raw = await _read_bounded_body(request, settings.resend_webhook_max_body_bytes)

    metrics: CommunicationMetrics = getattr(
        request.app.state, "communication_metrics", CommunicationMetrics()
    )
    request.app.state.communication_metrics = metrics
    try:
        verify_resend_signature(
            raw_body=raw,
            secret=secret.get_secret_value(),
            svix_id=request.headers.get("svix-id", ""),
            svix_timestamp=request.headers.get("svix-timestamp", ""),
            svix_signature=request.headers.get("svix-signature", ""),
            tolerance_seconds=settings.resend_webhook_timestamp_tolerance_seconds,
        )
    except InvalidWebhook:
        metrics.record("rejected_signature")
        raise HTTPException(status_code=401, detail="Invalid webhook") from None
    try:
        event_type, provider_reference, payload_digest, event_at = parse_resend_event(
            raw
        )
    except InvalidWebhook:
        metrics.record("malformed")
        raise HTTPException(status_code=400, detail="Malformed webhook") from None

    raw_db: Any = getattr(request.app.state, "mongo_database", None)
    if raw_db is None:
        raise HTTPException(status_code=503, detail="Webhook provider is unavailable")
    if isinstance(raw_db, MongoDatabase):
        if not raw_db.connected:
            raise HTTPException(
                status_code=503, detail="Webhook provider is unavailable"
            )
        database: Database = raw_db.database
    else:
        database = cast(Database, raw_db)

    event_id = request.headers["svix-id"]
    status_name = EVENT_STATUS[event_type]
    rank = EVENT_RANK[event_type]
    events_collection = database["provider_webhook_events"]

    async def _process_event(
        txn_session: AsyncClientSession | None,
    ) -> tuple[str, ProviderEventOutcome | None]:
        if (
            await events_collection.find_one(
                {"provider": "resend", "event_id": event_id},
                {"_id": 1},
                session=txn_session,
            )
            is not None
        ):
            return "duplicate", None

        query = {"provider_reference": provider_reference, "channel": "email"}
        auth_matches = await (
            database["auth_otp_delivery_outbox"]
            .find(query, {"_id": 1}, session=txn_session)
            .limit(2)
            .to_list(length=2)
        )
        notification_matches = await (
            database["notification_outbox"]
            .find(query, {"_id": 1}, session=txn_session)
            .limit(2)
            .to_list(length=2)
        )
        invitation_matches = await (
            database["organization_invitation_outbox"]
            .find(query, {"_id": 1}, session=txn_session)
            .limit(2)
            .to_list(length=2)
        )
        total_matches = (
            len(auth_matches) + len(notification_matches) + len(invitation_matches)
        )
        if total_matches == 0:
            outcome = ProviderEventOutcome.UNKNOWN_REFERENCE
        elif total_matches > 1:
            outcome = ProviderEventOutcome.AMBIGUOUS_REFERENCE
        elif auth_matches:
            outcome = await AuthOtpDeliveryOutboxRepository(
                database
            ).apply_provider_event(
                provider_reference=provider_reference,
                provider_status=status_name,
                event_id=event_id,
                event_at=event_at,
                event_rank=rank,
                session=txn_session,
            )
        elif notification_matches:
            outcome = await NotificationRepository(database).apply_provider_event(
                provider_reference=provider_reference,
                provider_status=status_name,
                event_id=event_id,
                event_at=event_at,
                event_rank=rank,
                session=txn_session,
            )
        else:
            outcome = await _apply_invitation_provider_event(
                database,
                provider_reference=provider_reference,
                provider_status=status_name,
                event_id=event_id,
                event_at=event_at,
                event_rank=rank,
                session=txn_session,
            )

        await events_collection.insert_one(
            {
                "provider": "resend",
                "event_id": event_id,
                "event_type": event_type,
                "provider_reference": provider_reference,
                "payload_digest": payload_digest,
                "event_at": event_at,
                "received_at": datetime.now(tz=event_at.tzinfo),
            },
            session=txn_session,
        )
        if outcome is ProviderEventOutcome.AMBIGUOUS_REFERENCE:
            return "ambiguous", outcome
        return "processed", outcome

    client = getattr(database, "client", None)
    start_session = getattr(client, "start_session", None)
    try:
        if callable(start_session):
            async with start_session() as session:
                result_status, outcome = await session.with_transaction(_process_event)
        else:
            result_status, outcome = await _process_event(None)
    except DuplicateKeyError:
        metrics.record("duplicate")
        return {"status": "duplicate"}

    if result_status == "duplicate":
        metrics.record("duplicate")
        return {"status": "duplicate"}
    if outcome is ProviderEventOutcome.AMBIGUOUS_REFERENCE:
        metrics.record("ambiguous_reference")
        return {"status": "ambiguous"}
    if outcome is ProviderEventOutcome.UNKNOWN_REFERENCE:
        metrics.record("unknown_reference")
    elif outcome is ProviderEventOutcome.ALREADY_PROCESSED:
        metrics.record("already_processed")
    elif outcome is ProviderEventOutcome.STALE:
        metrics.record("stale")
        if status_name in ("bounced", "complained", "failed"):
            metrics.record(_STATUS_METRIC[status_name])
    elif outcome is ProviderEventOutcome.APPLIED:
        metrics.record(_STATUS_METRIC[status_name])
    return {"status": "processed"}


async def _apply_invitation_provider_event(
    database: Database,
    *,
    provider_reference: str,
    provider_status: str,
    event_id: str,
    event_at: datetime,
    event_rank: int,
    session: AsyncClientSession | None = None,
) -> ProviderEventOutcome:
    collection = database["organization_invitation_outbox"]
    matches = await (
        collection.find(
            {"provider_reference": provider_reference, "channel": "email"},
            session=session,
        )
        .limit(2)
        .to_list(length=2)
    )
    if not matches:
        return ProviderEventOutcome.UNKNOWN_REFERENCE
    if len(matches) > 1:
        return ProviderEventOutcome.AMBIGUOUS_REFERENCE
    raw = matches[0]
    provider_event_rank = raw.get("provider_event_rank", 0)
    if not isinstance(provider_event_rank, int):
        provider_event_rank = 0
    if raw.get("provider_event_id") == event_id:
        return ProviderEventOutcome.ALREADY_PROCESSED
    if provider_event_rank > event_rank:
        return ProviderEventOutcome.STALE
    if provider_event_rank == event_rank:
        if raw.get("provider_status") == provider_status:
            return ProviderEventOutcome.ALREADY_PROCESSED
        return ProviderEventOutcome.STALE
    result = await collection.update_one(
        {
            "_id": raw["_id"],
            "provider_reference": provider_reference,
            "$or": [
                {"provider_event_rank": {"$lt": event_rank}},
                {"provider_event_rank": {"$exists": False}},
            ],
        },
        {
            "$set": {
                "provider_status": provider_status,
                "provider_event_id": event_id,
                "provider_event_at": event_at,
                "provider_event_rank": event_rank,
                "updated_at": datetime.now(tz=event_at.tzinfo),
            }
        },
        session=session,
    )
    if result.modified_count == 1:
        return ProviderEventOutcome.APPLIED
    return ProviderEventOutcome.STALE
