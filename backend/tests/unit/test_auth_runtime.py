import logging
from asyncio import Lock, gather
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import jwt
import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from fastapi import HTTPException
from pymongo import ReturnDocument

from app.core.config import Settings
from app.db.base import utc_now
from app.db.repository import Database
from app.integrations.otp.providers import MockOtpProvider
from app.modules.auth.audit_models import AuthAuditEventType
from app.modules.auth.delivery_crypto import (
    InvalidDeliveryPayload,
    OtpDeliveryCipher,
)
from app.modules.auth.delivery_outbox import AuthOtpDeliveryOutboxRepository
from app.modules.auth.delivery_worker import AuthOtpDeliveryWorker
from app.modules.auth.dependencies import (
    get_completed_principal,
    get_required_principal,
)
from app.modules.auth.models import (
    ActiveOtpChallengeDocument,
    AuthOtpDeliveryDocument,
    AuthSessionDocument,
    OtpChannel,
    OtpDeliveryErrorCode,
    OtpDeliveryStage,
    OtpDeliveryStatus,
    OtpPurpose,
)
from app.modules.auth.otp_repository import (
    ActiveOtpChallengeRepository,
    AuthSessionRepository,
    OtpChallengeRepository,
)
from app.modules.auth.rate_limit_models import AuthRateLimitDocument
from app.modules.auth.schemas import (
    LoginEmailOtpRequest,
    LoginPhoneOtpRequest,
    RegistrationEmailOtpRequest,
)
from app.modules.auth.service import AuthPrincipal, AuthService
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus

TEST_DELIVERY_KEY = Fernet.generate_key().decode("ascii")


class FakeCollection:
    def __init__(self) -> None:
        self.insert_one = AsyncMock()
        self.find_one = AsyncMock(return_value=None)
        self.find_one_and_update = AsyncMock(return_value=None)
        self.update_one = AsyncMock()
        self.update_many = AsyncMock(return_value=SimpleNamespace(modified_count=0))


class AtomicActiveChallengeCollection(FakeCollection):
    def __init__(self) -> None:
        super().__init__()
        self.document: dict[str, object] | None = None
        self.lock = Lock()
        self.find_one.side_effect = self._find_one
        self.find_one_and_update.side_effect = self._find_one_and_update
        self.update_one.side_effect = self._update_one
        self.update_many.side_effect = self._update_many

    @staticmethod
    def _matches(
        document: dict[str, object] | None,
        query: dict[str, object],
    ) -> bool:
        if document is None:
            return False
        for key, expected in query.items():
            actual = document.get(key)
            if isinstance(expected, dict):
                for operator, value in expected.items():
                    if operator == "$gt":
                        if (
                            not isinstance(actual, datetime)
                            or not isinstance(value, datetime)
                            or actual <= value
                        ):
                            return False
                    if operator == "$lt":
                        if (
                            not isinstance(actual, int)
                            or not isinstance(value, int)
                            or actual >= value
                        ):
                            return False
            elif actual != expected:
                return False
        return True

    async def _find_one(self, query: dict[str, object], *args: object) -> object:
        return deepcopy(self.document) if self._matches(self.document, query) else None

    async def _find_one_and_update(
        self,
        query: dict[str, object],
        update: dict[str, object],
        *,
        upsert: bool = False,
        **kwargs: object,
    ) -> object:
        async with self.lock:
            if self.document is None and upsert:
                self.document = {"_id": ObjectId(), "generation": 0}
                self.document.update(query)
            if not self._matches(self.document, query):
                return None
            assert self.document is not None
            increment = cast(dict[str, int], update.get("$inc", {}))
            for key, value in increment.items():
                current = self.document.get(key, 0)
                assert isinstance(current, int)
                self.document[key] = current + value
            changes = cast(dict[str, object], update.get("$set", {}))
            self.document.update(changes)
            return deepcopy(self.document)

    async def _update_one(
        self,
        query: dict[str, object],
        update: dict[str, object],
        **kwargs: object,
    ) -> SimpleNamespace:
        async with self.lock:
            if not self._matches(self.document, query):
                return SimpleNamespace(modified_count=0)
            assert self.document is not None
            increment = cast(dict[str, int], update.get("$inc", {}))
            for key, value in increment.items():
                current = self.document.get(key, 0)
                assert isinstance(current, int)
                self.document[key] = current + value
            changes = cast(dict[str, object], update.get("$set", {}))
            self.document.update(changes)
            return SimpleNamespace(modified_count=1)

    async def _update_many(
        self,
        query: dict[str, object],
        update: dict[str, object],
        **kwargs: object,
    ) -> SimpleNamespace:
        return await self._update_one(query, update, **kwargs)


class FakeDatabase:
    def __init__(self) -> None:
        self.collections: dict[str, FakeCollection] = {}

    def __getitem__(self, name: str) -> FakeCollection:
        if name == "auth_otp_active_challenges":
            return self.collections.setdefault(
                name,
                AtomicActiveChallengeCollection(),
            )
        return self.collections.setdefault(name, FakeCollection())


def test_delivery_cipher_encrypts_and_binds_payload_context() -> None:
    key = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    ).auth_delivery_encryption_key
    assert key is not None
    cipher = OtpDeliveryCipher(key)
    encrypted = cipher.encrypt(
        kind="identity",
        challenge_id="c" * 32,
        channel="email",
        purpose=OtpPurpose.LOGIN_EMAIL.value,
        value="person@example.org",
    )
    assert "person@example.org" not in encrypted
    assert (
        cipher.decrypt(
            encrypted,
            kind="identity",
            challenge_id="c" * 32,
            channel="email",
            purpose=OtpPurpose.LOGIN_EMAIL.value,
        )
        == "person@example.org"
    )
    with pytest.raises(InvalidDeliveryPayload):
        cipher.decrypt(
            encrypted,
            kind="identity",
            challenge_id="d" * 32,
            channel="email",
            purpose=OtpPurpose.LOGIN_EMAIL.value,
        )


def test_malformed_or_oversized_user_agent_is_sanitized() -> None:
    from app.modules.auth.device_info import summarize_user_agent

    assert summarize_user_agent("x" * 1025)["device_type"] == "unknown"
    assert summarize_user_agent(None)["browser_name"] is None


@pytest.mark.parametrize(
    ("purpose", "channel"),
    [
        (OtpPurpose.CONTACT_EXISTING_EMAIL, OtpChannel.EMAIL),
        (OtpPurpose.CONTACT_NEW_EMAIL, OtpChannel.EMAIL),
        (OtpPurpose.CONTACT_EXISTING_MOBILE, OtpChannel.PHONE),
        (OtpPurpose.CONTACT_NEW_MOBILE, OtpChannel.PHONE),
    ],
)
def test_contact_change_purposes_are_worker_eligible(
    purpose: OtpPurpose,
    channel: OtpChannel,
) -> None:
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    database = FakeDatabase()
    settings = build_auth_service(database)._settings
    worker = AuthOtpDeliveryWorker(
        cast(Database, database),
        settings,
        email_provider=MockOtpProvider(),
        sms_provider=MockOtpProvider(),
        logger=logging.getLogger("test.contact-worker"),
    )
    identity_digest = worker._identity_digest(
        user.normalized_email
        if channel is OtpChannel.EMAIL
        else user.phone_number or ""
    )

    eligible = worker._eligible(
        user,
        channel=channel,
        purpose=purpose,
        identity_digest=identity_digest,
    )
    assert eligible is not None


@pytest.mark.asyncio
async def test_delivery_outbox_claim_uses_atomic_expiring_lease() -> None:
    database = FakeDatabase()
    repository = AuthOtpDeliveryOutboxRepository(cast(Database, database))

    assert await repository.claim_next() is None

    call = database["auth_otp_delivery_outbox"].find_one_and_update.await_args
    assert call is not None
    query = call.args[0]
    assert query["expires_at"]["$gt"] is not None
    assert query["$or"][0]["status"]["$in"] == [
        OtpDeliveryStatus.PENDING_RESOLUTION.value,
        OtpDeliveryStatus.PENDING_DELIVERY.value,
    ]
    assert query["$or"][1]["lease_until"]["$lte"] is not None
    update = call.args[1]["$set"]
    assert update["status"] == OtpDeliveryStatus.PROCESSING.value
    assert len(update["lease_token"]) == 32
    assert update["lease_until"] > utc_now()


@pytest.mark.asyncio
async def test_mock_delivery_provider_deduplicates_idempotency_key() -> None:
    provider = MockOtpProvider()

    await provider.send("person@example.org", "012345", idempotency_key="challenge")
    await provider.send("person@example.org", "012345", idempotency_key="challenge")

    assert provider.deliveries == [("person@example.org", "012345")]


def build_auth_service(
    database: FakeDatabase,
    *,
    email_provider: MockOtpProvider | None = None,
    sms_provider: MockOtpProvider | None = None,
) -> AuthService:
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    return AuthService(
        cast(Database, database),
        settings,
        email_provider=email_provider,
        sms_provider=sms_provider,
        logger=logging.getLogger("test.auth"),
    )


@pytest.mark.asyncio
async def test_otp_consumption_is_atomic_and_checks_all_expiry_conditions() -> None:
    database = FakeDatabase()
    repository = OtpChallengeRepository(cast(Database, database))
    digest = "a" * 64

    assert (
        await repository.consume(
            "opaque-challenge",
            otp_digest=digest,
            maximum_attempts=5,
        )
        is None
    )

    call = database["auth_otp_challenges"].find_one_and_update.await_args
    assert call is not None
    query = call.args[0]
    assert query["challenge_id"] == "opaque-challenge"
    assert query["otp_digest"] == digest
    assert query["attempt_count"] == {"$lt": 5}
    assert query["consumed_at"] is None
    assert query["invalidated_at"] is None
    assert query["expires_at"]["$gt"] is not None
    update = call.args[1]
    consumed_at = update["$set"]["consumed_at"]
    assert isinstance(consumed_at, datetime)
    assert consumed_at.tzinfo == UTC
    assert call.kwargs["return_document"] == ReturnDocument.AFTER


@pytest.mark.asyncio
async def test_failed_attempt_increment_cannot_exceed_configured_limit() -> None:
    database = FakeDatabase()
    repository = OtpChallengeRepository(cast(Database, database))

    await repository.increment_attempt("opaque-challenge", maximum_attempts=5)

    call = database["auth_otp_challenges"].update_one.await_args
    assert call is not None
    assert call.args[0]["attempt_count"] == {"$lt": 5}
    assert call.args[0]["expires_at"]["$gt"] is not None
    assert call.args[0]["consumed_at"] is None
    assert call.args[0]["invalidated_at"] is None
    assert call.args[1] == {"$inc": {"attempt_count": 1}}


@pytest.mark.asyncio
async def test_mocked_concurrent_otp_consumption_has_one_winner() -> None:
    now = datetime.now(UTC)
    database = FakeDatabase()
    database["auth_otp_challenges"].find_one_and_update.side_effect = [
        {
            "_id": ObjectId(),
            "challenge_id": "c" * 32,
            "user_id": ObjectId(),
            "channel": "email",
            "purpose": "login_email",
            "identifier_digest": "a" * 64,
            "otp_digest": "b" * 64,
            "attempt_count": 0,
            "created_at": now,
            "expires_at": now + timedelta(minutes=5),
            "consumed_at": now,
            "invalidated_at": None,
        },
        None,
    ]
    repository = OtpChallengeRepository(cast(Database, database))

    first = await repository.consume(
        "c" * 32,
        otp_digest="b" * 64,
        maximum_attempts=5,
    )
    second = await repository.consume(
        "c" * 32,
        otp_digest="b" * 64,
        maximum_attempts=5,
    )

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_simultaneous_resends_leave_one_atomic_current_generation() -> None:
    database = FakeDatabase()
    repository = ActiveOtpChallengeRepository(cast(Database, database))
    identity_digest = "a" * 64
    expires_at = utc_now() + timedelta(minutes=5)

    slots = await gather(
        *(
            repository.supersede(
                identity_digest=identity_digest,
                channel=OtpChannel.EMAIL,
                purpose=OtpPurpose.LOGIN_EMAIL,
                challenge_id=challenge_id,
                user_id=None,
                otp_digest=None,
                expires_at=expires_at,
            )
            for challenge_id in ("a" * 32, "b" * 32)
        )
    )

    assert sorted(slot.generation for slot in slots) == [1, 2]
    active_collection = cast(
        AtomicActiveChallengeCollection,
        database["auth_otp_active_challenges"],
    )
    current = active_collection.document
    assert current is not None
    assert current["generation"] == 2
    assert current["challenge_id"] in {"a" * 32, "b" * 32}


@pytest.mark.asyncio
async def test_stale_generation_cannot_change_current_slot() -> None:
    database = FakeDatabase()
    repository = ActiveOtpChallengeRepository(cast(Database, database))
    identity_digest = "a" * 64
    expires_at = utc_now() + timedelta(minutes=5)
    stale = await repository.supersede(
        identity_digest=identity_digest,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        challenge_id="a" * 32,
        user_id=None,
        otp_digest=None,
        expires_at=expires_at,
    )
    current = await repository.supersede(
        identity_digest=identity_digest,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        challenge_id="b" * 32,
        user_id=None,
        otp_digest=None,
        expires_at=expires_at,
    )

    assert not await repository.activate(
        challenge_id=stale.challenge_id,
        generation=stale.generation,
        user_id=ObjectId(),
        otp_digest="c" * 64,
    )
    assert not await repository.invalidate(
        stale.challenge_id,
        generation=stale.generation,
    )
    assert (
        await repository.consume(
            stale.challenge_id,
            generation=stale.generation,
            otp_digest="c" * 64,
            maximum_attempts=5,
        )
        is None
    )
    active_collection = cast(
        AtomicActiveChallengeCollection,
        database["auth_otp_active_challenges"],
    )
    stored = active_collection.document
    assert stored is not None
    assert stored["challenge_id"] == current.challenge_id
    assert stored["generation"] == current.generation
    assert stored["invalidated_at"] is None


@pytest.mark.asyncio
async def test_delivery_worker_never_sends_superseded_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    service = build_auth_service(database, email_provider=provider)
    worker = AuthOtpDeliveryWorker(
        cast(Database, database),
        service._settings,
        email_provider=provider,
        sms_provider=None,
        logger=logging.getLogger("test-auth-delivery"),
    )
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    identity_digest = worker._identity_digest(user.normalized_email)
    stale = await worker._challenges.supersede(
        identity_digest=identity_digest,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        challenge_id="a" * 32,
        user_id=user.id,
        otp_digest="b" * 64,
        expires_at=now + timedelta(minutes=5),
    )
    await worker._challenges.supersede(
        identity_digest=identity_digest,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        challenge_id="c" * 32,
        user_id=user.id,
        otp_digest="d" * 64,
        expires_at=now + timedelta(minutes=5),
    )
    delivery = AuthOtpDeliveryDocument(
        challenge_id=stale.challenge_id,
        generation=stale.generation,
        user_id=user.id,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        identity_digest=identity_digest,
        otp_digest="b" * 64,
        encrypted_code=worker._cipher.encrypt(
            kind="otp",
            challenge_id=stale.challenge_id,
            channel=OtpChannel.EMAIL.value,
            purpose=OtpPurpose.LOGIN_EMAIL.value,
            value="012345",
        ),
        request_id="stale-delivery",
        ip_hash="e" * 64,
        stage=OtpDeliveryStage.DELIVERY,
        status=OtpDeliveryStatus.PROCESSING,
        available_at=now,
        expires_at=now + timedelta(minutes=5),
        created_at=now,
        updated_at=now,
        lease_until=now + timedelta(seconds=60),
        lease_token="lease-token",
    )
    monkeypatch.setattr(worker._users, "get", AsyncMock(return_value=user))
    finish = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._outbox, "finish", finish)
    monkeypatch.setattr(worker._audit, "append", AsyncMock())

    await worker._deliver(delivery)

    assert provider.deliveries == []
    finish.assert_awaited_once()
    assert finish.await_args is not None
    assert finish.await_args.kwargs["status"] is OtpDeliveryStatus.FAILED


@pytest.mark.asyncio
async def test_active_otp_consumption_is_atomic_and_generation_fenced() -> None:
    database = FakeDatabase()
    repository = ActiveOtpChallengeRepository(cast(Database, database))
    slot = await repository.supersede(
        identity_digest="d" * 64,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        challenge_id="e" * 32,
        user_id=ObjectId(),
        otp_digest="f" * 64,
        expires_at=utc_now() + timedelta(minutes=5),
    )

    first, second = await gather(
        *(
            repository.consume(
                slot.challenge_id,
                generation=slot.generation,
                otp_digest="f" * 64,
                maximum_attempts=5,
            )
            for _ in range(2)
        )
    )

    assert (first is None) != (second is None)


@pytest.mark.asyncio
async def test_session_repository_persists_the_token_session_identifier() -> None:
    database = FakeDatabase()
    repository = AuthSessionRepository(cast(Database, database))
    session_id = ObjectId()
    user_id = ObjectId()
    expires_at = datetime.now(UTC) + timedelta(days=1)

    session = await repository.create(
        session_id=session_id,
        user_id=user_id,
        refresh_generation=0,
        refresh_token_digest="b" * 64,
        identity_digest="c" * 64,
        expires_at=expires_at,
    )

    inserted = database["auth_sessions"].insert_one.await_args
    assert inserted is not None
    assert inserted.args[0]["_id"] == session_id
    assert session.id == session_id
    assert session.user_id == user_id
    assert session.identity_digest == "c" * 64


@pytest.mark.asyncio
async def test_access_and_refresh_jwt_reference_persisted_session() -> None:
    database = FakeDatabase()
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    service = AuthService(
        cast(Database, database),
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.auth"),
    )
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=utc_now(),
    )

    tokens = await service._create_session(user)
    access_claims = jwt.decode(
        tokens.access_token,
        "j" * 32,
        algorithms=["HS256"],
        audience=settings.auth_jwt_audience,
        issuer=settings.auth_jwt_issuer,
    )
    refresh_claims = jwt.decode(
        tokens.refresh_token,
        "j" * 32,
        algorithms=["HS256"],
        audience=settings.auth_jwt_audience,
        issuer=settings.auth_jwt_issuer,
    )
    stored = database["auth_sessions"].insert_one.await_args

    assert stored is not None
    assert access_claims["sid"] == refresh_claims["sid"] == str(stored.args[0]["_id"])
    assert refresh_claims["token_type"] == "refresh"
    assert tokens.onboarding_status == user.onboarding_status.value
    assert stored.args[0]["identity_digest"] == service._user_identity_digest(user)
    assert stored.args[0]["refresh_token_digest"] == service._refresh_digest(
        tokens.refresh_token
    )
    assert tokens.refresh_token not in str(stored.args[0])


@pytest.mark.asyncio
async def test_invalid_or_expired_access_jwt_is_rejected() -> None:
    database = FakeDatabase()
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    service = AuthService(
        cast(Database, database),
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.auth"),
    )
    now = datetime.now(UTC) - timedelta(minutes=5)
    expired = jwt.encode(
        {
            "sub": str(ObjectId()),
            "sid": str(ObjectId()),
            "jti": "expired",
            "token_type": "access",
            "iat": now,
            "exp": now + timedelta(minutes=1),
            "iss": settings.auth_jwt_issuer,
            "aud": settings.auth_jwt_audience,
        },
        "j" * 32,
        algorithm="HS256",
    )

    with pytest.raises(HTTPException) as error:
        service._decode_token(expired, "access")
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_idle_session_rejects_otherwise_valid_access_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    service = build_auth_service(database)
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="idle@example.org",
        normalized_email="idle@example.org",
        full_name="Idle Customer",
        email_verified_at=now,
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    session = AuthSessionDocument(
        id=ObjectId(),
        user_id=user.id,
        refresh_generation=0,
        refresh_token_digest="a" * 64,
        identity_digest=service._user_identity_digest(user),
        created_at=now - timedelta(days=1),
        last_used_at=now
        - timedelta(minutes=service._settings.auth_idle_session_minutes + 1),
        expires_at=now + timedelta(days=1),
    )
    monkeypatch.setattr(service._sessions, "get", AsyncMock(return_value=session))
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    access = service._create_access_token(user, session)

    with pytest.raises(HTTPException) as error:
        await service.authenticate_access_token(access)
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_contact_change_invalidates_stale_session_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    service = AuthService(
        cast(Database, database),
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.auth"),
    )
    now = utc_now()
    original_user = UserDocument(
        id=ObjectId(),
        email="old@example.org",
        normalized_email="old@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
    )
    changed_user = original_user.model_copy(
        update={
            "email": "new@example.org",
            "normalized_email": "new@example.org",
        }
    )
    session_id = ObjectId()
    session = AuthSessionDocument(
        id=session_id,
        user_id=original_user.id,
        refresh_generation=0,
        refresh_token_digest="a" * 64,
        identity_digest=service._user_identity_digest(original_user),
        created_at=now,
        last_used_at=now,
        expires_at=now + timedelta(days=1),
    )
    access = service._create_access_token(original_user, session)
    refresh = service._create_refresh_token(
        original_user,
        session_id,
        0,
        session.expires_at,
    )
    monkeypatch.setattr(service._sessions, "get", AsyncMock(return_value=session))
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=changed_user))

    with pytest.raises(HTTPException) as access_error:
        await service.authenticate_access_token(access)
    with pytest.raises(HTTPException) as refresh_error:
        await service.refresh(
            refresh,
            client_ip="127.0.0.1",
            request_id="request-id",
        )

    assert access_error.value.status_code == refresh_error.value.status_code == 401


@pytest.mark.asyncio
async def test_disabled_account_cannot_use_access_or_refresh_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    service = build_auth_service(database)
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        onboarding_status=OnboardingStatus.COMPLETED,
        status=UserStatus.SUSPENDED,
    )
    session_id = ObjectId()
    session = AuthSessionDocument(
        id=session_id,
        user_id=user.id,
        refresh_generation=0,
        refresh_token_digest="a" * 64,
        identity_digest=service._user_identity_digest(user),
        created_at=now,
        last_used_at=now,
        expires_at=now + timedelta(days=1),
    )
    access = service._create_access_token(user, session)
    refresh = service._create_refresh_token(
        user,
        session_id,
        0,
        session.expires_at,
    )
    monkeypatch.setattr(service._sessions, "get", AsyncMock(return_value=session))
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))

    with pytest.raises(HTTPException) as access_error:
        await service.authenticate_access_token(access)
    with pytest.raises(HTTPException) as refresh_error:
        await service.refresh(
            refresh,
            client_ip="127.0.0.1",
            request_id="disabled-account",
        )

    assert access_error.value.status_code == refresh_error.value.status_code == 401


@pytest.mark.asyncio
async def test_protected_dependencies_gate_access_and_onboarding() -> None:
    with pytest.raises(HTTPException) as unauthenticated:
        await get_required_principal(None)
    assert unauthenticated.value.status_code == 401

    user = UserDocument(
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        onboarding_status=OnboardingStatus.PENDING_ONBOARDING,
    )
    session = AuthSessionDocument(
        user_id=user.id,
        refresh_token_digest="a" * 64,
        identity_digest="b" * 64,
        expires_at=utc_now() + timedelta(days=1),
    )
    principal = AuthPrincipal(user=user, session=session)

    with pytest.raises(HTTPException) as incomplete:
        await get_completed_principal(principal)
    assert incomplete.value.status_code == 403


@pytest.mark.asyncio
async def test_refresh_token_reuse_revokes_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    service = AuthService(
        cast(Database, database),
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.auth"),
    )
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    session_id = ObjectId()
    session = AuthSessionDocument(
        id=session_id,
        user_id=user.id,
        refresh_generation=0,
        refresh_token_digest="a" * 64,
        identity_digest=service._user_identity_digest(user),
        created_at=now,
        last_used_at=now,
        expires_at=now + timedelta(days=1),
    )
    refresh = service._create_refresh_token(
        user,
        session_id,
        0,
        session.expires_at,
    )
    monkeypatch.setattr(service._sessions, "get", AsyncMock(return_value=session))
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(service._sessions, "rotate", AsyncMock(return_value=None))
    revoke = AsyncMock(return_value=True)
    monkeypatch.setattr(service._sessions, "revoke", revoke)
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    audit = AsyncMock()
    monkeypatch.setattr(service, "_audit_event", audit)

    from tests.unit.test_contact_change_workflow import _FakeTxnSession

    txn = _FakeTxnSession()
    monkeypatch.setattr(
        database, "client", SimpleNamespace(start_session=lambda: txn), raising=False
    )
    with pytest.raises(HTTPException) as error:
        await service.refresh(
            refresh,
            client_ip="127.0.0.1",
            request_id="request-id",
        )

    assert error.value.status_code == 401
    revoke.assert_awaited_once_with(
        session_id, reason="refresh_reuse", user_id=user.id, session=txn
    )
    intent = database["notification_outbox"].insert_one
    intent.assert_awaited_once()
    assert intent.await_args is not None and audit.await_args is not None
    assert intent.await_args.kwargs["session"] is txn
    assert audit.await_args.kwargs["session"] is txn
    audit_call = audit.await_args
    assert audit_call is not None
    assert audit_call.kwargs["event_type"] is (
        AuthAuditEventType.REFRESH_REUSE_DETECTED
    )


@pytest.mark.asyncio
async def test_rate_limit_failure_is_audited_with_only_hashed_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    service = AuthService(
        cast(Database, database),
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.auth"),
    )
    now = utc_now()

    def counter(scope: str, count: int) -> AuthRateLimitDocument:
        return AuthRateLimitDocument(
            scope=scope,
            identifier_hash="a" * 64,
            window_started_at=now,
            expires_at=now + timedelta(minutes=15),
            count=count,
            created_at=now,
            updated_at=now,
        )

    monkeypatch.setattr(
        service._limits,
        "increment",
        AsyncMock(
            side_effect=[
                (counter("registration:identity", 6), False),
                (counter("registration:ip", 1), False),
                (counter("audit_rl:registration", 1), True),
            ]
        ),
    )

    with pytest.raises(HTTPException) as error:
        await service._check_rate_limits(
            scope="registration",
            identity="customer@example.org",
            client_ip="127.0.0.1",
            request_id="request-id",
        )

    assert error.value.status_code == 429
    inserted = database["auth_audit_events"].insert_one.await_args
    assert inserted is not None
    audit_document = inserted.args[0]
    assert audit_document["event_type"] == AuthAuditEventType.RATE_LIMIT_EXCEEDED.value
    assert audit_document["normalized_email_hash"] != "customer@example.org"
    assert "customer@example.org" not in str(audit_document)


@pytest.mark.asyncio
async def test_resend_cooldown_rejects_and_audits_repeat_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    service = build_auth_service(database)
    now = utc_now()
    counter = AuthRateLimitDocument(
        scope="otp_cooldown:login_email",
        identifier_hash="a" * 64,
        window_started_at=now,
        expires_at=now + timedelta(seconds=60),
        count=2,
        created_at=now,
        updated_at=now,
    )
    monkeypatch.setattr(
        service._limits,
        "increment",
        AsyncMock(return_value=(counter, False)),
    )

    with pytest.raises(HTTPException) as error:
        await service._check_cooldown(
            OtpPurpose.LOGIN_EMAIL,
            "customer@example.org",
            client_ip="127.0.0.1",
            request_id="repeat-request",
        )

    assert error.value.status_code == 429
    inserted = database["auth_audit_events"].insert_one.await_args
    assert inserted is not None
    assert (
        inserted.args[0]["event_type"] == AuthAuditEventType.RATE_LIMIT_EXCEEDED.value
    )


@pytest.mark.asyncio
async def test_verified_registration_identity_uses_same_resend_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    service = build_auth_service(database, email_provider=MockOtpProvider())
    verified_user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=utc_now(),
        onboarding_status=OnboardingStatus.PENDING_PHONE_VERIFICATION,
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    cooldown = AsyncMock(side_effect=[None, HTTPException(status_code=429)])
    monkeypatch.setattr(service, "_check_cooldown", cooldown)
    lookup = AsyncMock(return_value=verified_user)
    monkeypatch.setattr(service._users, "get_by_email", lookup)
    request = RegistrationEmailOtpRequest(
        email=verified_user.email,
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        phone_number="+447911123456",
        terms_accepted=True,
    )

    await service.request_registration_email(
        request,
        client_ip="127.0.0.1",
        request_id="first-registration-request",
    )
    with pytest.raises(HTTPException) as error:
        await service.request_registration_email(
            request,
            client_ip="127.0.0.1",
            request_id="second-registration-request",
        )

    assert error.value.status_code == 429
    assert cooldown.await_count == 2
    lookup.assert_not_awaited()


@pytest.mark.asyncio
async def test_login_request_does_not_resolve_accounts_or_send_synchronously(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    service = build_auth_service(database, email_provider=provider)
    users = [
        UserDocument(
            id=ObjectId(),
            email="customer@example.org",
            normalized_email="customer@example.org",
            full_name="Casey Customer",
            email_verified_at=utc_now(),
            phone_verified_at=utc_now(),
            status=UserStatus.ACTIVE,
            onboarding_status=OnboardingStatus.COMPLETED,
        ),
        UserDocument(
            id=ObjectId(),
            email="customer@example.org",
            normalized_email="customer@example.org",
            full_name="Casey Customer",
            status=UserStatus.SUSPENDED,
        ),
        UserDocument(
            id=ObjectId(),
            email="customer@example.org",
            normalized_email="customer@example.org",
            full_name="Casey Customer",
            onboarding_status=OnboardingStatus.PENDING_EMAIL_VERIFICATION,
        ),
    ]
    lookup = AsyncMock(side_effect=[users[0], None, users[1], users[2]])
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    monkeypatch.setattr(service, "_audit_event", AsyncMock())
    monkeypatch.setattr(service._users, "get_by_email", lookup)
    monkeypatch.setattr(service._outbox, "cancel_pending", AsyncMock(return_value=0))

    challenge_ids = [
        await service.request_login(
            LoginEmailOtpRequest(email="customer@example.org"),
            client_ip="127.0.0.1",
            request_id=f"login-{index}",
        )
        for index in range(4)
    ]

    assert all(len(challenge_id) == 32 for challenge_id in challenge_ids)
    assert len(set(challenge_ids)) == 4
    lookup.assert_not_awaited()
    assert provider.deliveries == []
    records = database["auth_otp_delivery_outbox"].insert_one.await_args_list
    assert len(records) == 4
    for record in records:
        document = record.args[0]
        assert document["status"] == OtpDeliveryStatus.PENDING_RESOLUTION.value
        assert document["encrypted_identity"] != "customer@example.org"
        assert "customer@example.org" not in str(document)
        assert document["otp_digest"] is None
        assert document["encrypted_code"] is None


@pytest.mark.asyncio
async def test_delivery_worker_suppresses_unknown_account_without_sending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    worker = AuthOtpDeliveryWorker(
        cast(Database, database),
        settings,
        email_provider=provider,
        sms_provider=None,
        logger=logging.getLogger("test.auth.worker"),
    )
    now = utc_now()
    challenge_id = "c" * 32
    identity_digest = "a" * 64
    delivery = AuthOtpDeliveryDocument(
        challenge_id=challenge_id,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        identity_digest=identity_digest,
        encrypted_identity=worker._cipher.encrypt(
            kind="identity",
            challenge_id=challenge_id,
            channel="email",
            purpose=OtpPurpose.LOGIN_EMAIL.value,
            value="unknown@example.org",
        ),
        request_id="request-id",
        ip_hash="b" * 64,
        stage=OtpDeliveryStage.RESOLUTION,
        status=OtpDeliveryStatus.PROCESSING,
        available_at=now,
        expires_at=now + timedelta(minutes=5),
        lease_until=now + timedelta(seconds=60),
        lease_token="lease-token",
        created_at=now,
        updated_at=now,
    )
    monkeypatch.setattr(worker._outbox, "claim_next", AsyncMock(return_value=delivery))
    monkeypatch.setattr(worker._users, "get_by_email", AsyncMock(return_value=None))
    finish = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._outbox, "finish", finish)

    assert await worker.process_once()
    finish.assert_awaited_once_with(delivery, status=OtpDeliveryStatus.SUPPRESSED)
    assert provider.deliveries == []


@pytest.mark.asyncio
async def test_login_delivery_provider_failure_is_durably_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    provider.failure = True
    service = build_auth_service(database, email_provider=provider)
    worker = AuthOtpDeliveryWorker(
        cast(Database, database),
        service._settings,
        email_provider=provider,
        sms_provider=None,
        logger=logging.getLogger("test.auth.worker"),
    )
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=utc_now(),
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    now = utc_now()
    challenge_id = "c" * 32
    code = "012345"
    identity_digest = service._identity_digest(user.normalized_email)
    challenge = ActiveOtpChallengeDocument(
        challenge_id=challenge_id,
        generation=1,
        user_id=user.id,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        identity_digest=identity_digest,
        otp_digest=service._otp_digest(challenge_id, user.id, code),
        expires_at=now + timedelta(minutes=5),
    )
    delivery = AuthOtpDeliveryDocument(
        challenge_id=challenge_id,
        generation=challenge.generation,
        user_id=user.id,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.LOGIN_EMAIL,
        identity_digest=identity_digest,
        otp_digest=challenge.otp_digest,
        encrypted_code=worker._cipher.encrypt(
            kind="otp",
            challenge_id=challenge_id,
            channel="email",
            purpose=OtpPurpose.LOGIN_EMAIL.value,
            value=code,
        ),
        request_id="request-id",
        ip_hash="a" * 64,
        stage=OtpDeliveryStage.DELIVERY,
        status=OtpDeliveryStatus.PROCESSING,
        available_at=now,
        expires_at=challenge.expires_at,
        lease_until=now + timedelta(seconds=60),
        lease_token="lease-token",
        created_at=now,
        updated_at=now,
    )
    monkeypatch.setattr(worker._outbox, "claim_next", AsyncMock(return_value=delivery))
    monkeypatch.setattr(
        worker._outbox,
        "begin_delivery_attempt",
        AsyncMock(return_value=delivery.model_copy(update={"delivery_attempts": 1})),
    )
    monkeypatch.setattr(worker._outbox, "authorize_send", AsyncMock(return_value=True))
    retry = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._outbox, "retry", retry)
    monkeypatch.setattr(worker._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(
        worker._challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )

    assert await worker.process_once()
    assert provider.deliveries == []
    retry.assert_awaited_once()
    assert retry.await_args is not None
    assert retry.await_args.kwargs["error_code"] is (
        OtpDeliveryErrorCode.PROVIDER_UNAVAILABLE
    )
    assert retry.await_args.kwargs["available_at"] > now


@pytest.mark.asyncio
async def test_failed_otp_verification_increments_attempt_and_returns_generic_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    service = build_auth_service(database)
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
    )
    challenge = ActiveOtpChallengeDocument(
        challenge_id="c" * 32,
        generation=1,
        user_id=user.id,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.REGISTRATION_EMAIL,
        identity_digest=service._identity_digest(user.normalized_email),
        otp_digest="b" * 64,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=5),
    )
    monkeypatch.setattr(
        service._active_challenges,
        "get_by_challenge_id",
        AsyncMock(return_value=challenge),
    )
    monkeypatch.setattr(
        service._active_challenges,
        "consume",
        AsyncMock(return_value=None),
    )
    increment = AsyncMock(return_value=True)
    monkeypatch.setattr(service._active_challenges, "increment_attempt", increment)
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())

    with pytest.raises(HTTPException) as error:
        await service.verify_otp(
            challenge_id=challenge.challenge_id,
            code="000000",
            client_ip="127.0.0.1",
            request_id="invalid-otp",
        )

    assert error.value.status_code == 400
    assert error.value.detail == "Invalid or expired code"
    increment.assert_awaited_once_with(
        challenge.challenge_id,
        generation=challenge.generation,
        maximum_attempts=service._settings.auth_otp_max_attempts,
    )


@pytest.mark.asyncio
async def test_challenge_request_persists_only_encrypted_delivery_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    settings = Settings(
        _env_file=None,
        environment="testing",
        auth_enabled=True,
        auth_jwt_secret="j" * 32,
        auth_otp_secret="o" * 32,
        auth_delivery_encryption_key=TEST_DELIVERY_KEY,
    )
    provider = MockOtpProvider()
    service = AuthService(
        cast(Database, database),
        settings,
        email_provider=provider,
        sms_provider=None,
        logger=logging.getLogger("test.auth"),
    )
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
    )
    monkeypatch.setattr("app.modules.auth.service.secrets.randbelow", lambda _: 123)

    challenge_id = await service._send_challenge(
        user=user,
        channel=OtpChannel.EMAIL,
        purpose=OtpPurpose.REGISTRATION_EMAIL,
        identity=user.email,
        request_id="request-id",
        client_ip="127.0.0.1",
    )

    assert len(challenge_id) >= 32
    inserted = database["auth_otp_delivery_outbox"].insert_one.await_args
    assert inserted is not None
    stored_delivery = inserted.args[0]
    delivered_code = service._delivery_cipher.decrypt(
        stored_delivery["encrypted_code"],
        kind="otp",
        challenge_id=challenge_id,
        channel="email",
        purpose=OtpPurpose.REGISTRATION_EMAIL.value,
    )
    assert delivered_code == "000123"
    assert "000123" not in str(stored_delivery)
    assert provider.deliveries == []


@pytest.mark.asyncio
async def test_successful_registration_email_otp_creates_pending_phone_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    service = build_auth_service(database, email_provider=provider)
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        first_name="Casey",
        last_name="Customer",
        phone_number="+447911123456",
        terms_accepted_at=now,
        terms_version="2026-01",
        onboarding_status=OnboardingStatus.PENDING_EMAIL_VERIFICATION,
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    lookup = AsyncMock()
    monkeypatch.setattr(service._users, "get_by_email", lookup)
    request_data = RegistrationEmailOtpRequest(
        email=user.email,
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        phone_number=user.phone_number,
        terms_accepted=True,
    )

    challenge_id = await service.request_registration_email(
        request_data,
        client_ip="127.0.0.1",
        request_id="registration-request",
    )
    lookup.assert_not_awaited()

    stored_delivery = database["auth_otp_delivery_outbox"].insert_one.await_args
    assert stored_delivery is not None
    delivery_document = stored_delivery.args[0]
    assert delivery_document["encrypted_registration"] is not None
    assert user.phone_number is not None
    for personal_value in (user.email, "Casey", "Customer", user.phone_number):
        assert personal_value not in str(delivery_document)
    worker = AuthOtpDeliveryWorker(
        cast(Database, database),
        service._settings,
        email_provider=provider,
        sms_provider=None,
        logger=logging.getLogger("test.auth.worker"),
    )
    claimed_delivery = AuthOtpDeliveryDocument.model_validate(
        delivery_document
    ).model_copy(
        update={
            "status": OtpDeliveryStatus.PROCESSING,
            "lease_token": "lease-token",
            "lease_until": utc_now() + timedelta(seconds=60),
        }
    )
    monkeypatch.setattr(
        worker._outbox,
        "claim_next",
        AsyncMock(return_value=claimed_delivery),
    )
    monkeypatch.setattr(worker._users, "get_by_email", AsyncMock(return_value=None))
    monkeypatch.setattr(
        worker._users,
        "create_pending_registration",
        AsyncMock(return_value=user),
    )
    promote = AsyncMock(return_value=True)
    monkeypatch.setattr(worker._outbox, "promote_to_delivery", promote)
    monkeypatch.setattr(
        "app.modules.auth.delivery_worker.secrets.randbelow",
        lambda _: 123,
    )
    assert await worker.process_once()
    promote.assert_awaited_once()
    promote_call = promote.await_args
    assert promote_call is not None
    assert promote_call.kwargs["user_id"] == user.id
    delivered_code = service._delivery_cipher.decrypt(
        promote_call.kwargs["encrypted_code"],
        kind="otp",
        challenge_id=challenge_id,
        channel="email",
        purpose=OtpPurpose.REGISTRATION_EMAIL.value,
    )
    generation = int(delivery_document["generation"])
    assert await service._active_challenges.activate(
        challenge_id=challenge_id,
        generation=generation,
        user_id=user.id,
        otp_digest=promote_call.kwargs["otp_digest"],
    )
    challenge = await service._active_challenges.get_by_challenge_id(challenge_id)
    assert challenge is not None
    challenge_bson = challenge.to_bson()
    assert challenge_bson["otp_digest"] == service._otp_digest(
        challenge_id,
        user.id,
        delivered_code,
    )
    assert delivered_code not in str(challenge_bson)
    verified_user = user.model_copy(
        update={
            "email_verified_at": utc_now(),
            "onboarding_status": OnboardingStatus.PENDING_PHONE_VERIFICATION,
        }
    )
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(
        service._users,
        "mark_email_verified",
        AsyncMock(return_value=verified_user),
    )

    result_user, tokens, purpose = await service.verify_otp(
        challenge_id=challenge_id,
        code=delivered_code,
        client_ip="127.0.0.1",
        request_id="registration-verify",
        allowed_purposes=frozenset({OtpPurpose.REGISTRATION_EMAIL}),
    )

    assert purpose == OtpPurpose.REGISTRATION_EMAIL.value
    assert result_user.onboarding_status is OnboardingStatus.PENDING_PHONE_VERIFICATION
    assert tokens is not None
    assert tokens.refresh_token == ""
    assert tokens.session.user_id == user.id


@pytest.mark.asyncio
async def test_successful_registration_phone_otp_enters_pending_onboarding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    service = build_auth_service(database, sms_provider=provider)
    now = utc_now()
    phone_number = "+447911123456"
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number=phone_number,
        onboarding_status=OnboardingStatus.PENDING_PHONE_VERIFICATION,
    )
    session_tokens = await service._create_registration_session(user)
    principal = AuthPrincipal(
        user=user,
        session=session_tokens.session,
        scope="registration",
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    challenge_id = await service.request_registration_phone(
        principal,
        client_ip="127.0.0.1",
        request_id="phone-request",
    )

    inserted = database["auth_otp_delivery_outbox"].insert_one.await_args
    assert inserted is not None
    outbox_document = inserted.args[0]
    delivered_code = service._delivery_cipher.decrypt(
        outbox_document["encrypted_code"],
        kind="otp",
        challenge_id=challenge_id,
        channel="phone",
        purpose=OtpPurpose.REGISTRATION_PHONE.value,
    )
    challenge = await service._active_challenges.get_by_challenge_id(challenge_id)
    assert challenge is not None
    assert challenge.channel is OtpChannel.PHONE
    assert challenge.challenge_id == challenge_id
    verified_user = user.model_copy(
        update={
            "phone_verified_at": utc_now(),
            "status": UserStatus.ACTIVE,
            "onboarding_status": OnboardingStatus.COMPLETED,
        }
    )
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(
        service._users,
        "mark_phone_verified",
        AsyncMock(return_value=verified_user),
    )

    result_user, tokens, purpose = await service.verify_otp(
        challenge_id=challenge_id,
        code=delivered_code,
        client_ip="127.0.0.1",
        request_id="phone-verify",
        principal=principal,
        allowed_purposes=frozenset({OtpPurpose.REGISTRATION_PHONE}),
    )

    assert purpose == OtpPurpose.REGISTRATION_PHONE.value
    assert result_user.onboarding_status is OnboardingStatus.COMPLETED
    assert tokens is not None
    assert tokens.refresh_token


@pytest.mark.asyncio
async def test_successful_email_login_creates_rotatable_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    service = build_auth_service(database, email_provider=provider)
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    monkeypatch.setattr(service._users, "get_by_email", AsyncMock(return_value=user))
    challenge_id = await service.request_login(
        LoginEmailOtpRequest(email=user.email),
        client_ip="127.0.0.1",
        request_id="login-request",
    )
    delivered_code = "012345"
    challenge = await service._active_challenges.get_by_challenge_id(challenge_id)
    assert challenge is not None
    assert await service._active_challenges.activate(
        challenge_id=challenge_id,
        generation=challenge.generation,
        user_id=user.id,
        otp_digest=service._otp_digest(challenge_id, user.id, delivered_code),
    )
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(service._users, "record_login", AsyncMock(return_value=user))

    result_user, tokens, purpose = await service.verify_otp(
        challenge_id=challenge_id,
        code=delivered_code,
        client_ip="127.0.0.1",
        request_id="login-verify",
        allowed_purposes=frozenset({OtpPurpose.LOGIN_EMAIL}),
    )

    assert result_user.id == user.id
    assert purpose == OtpPurpose.LOGIN_EMAIL.value
    assert tokens is not None
    assert tokens.session.user_id == user.id
    assert tokens.refresh_token


@pytest.mark.asyncio
async def test_successful_phone_login_uses_verified_e164_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    provider = MockOtpProvider()
    service = build_auth_service(database, sms_provider=provider)
    now = utc_now()
    phone_number = "+447911123456"
    user = UserDocument(
        id=ObjectId(),
        email="casey@example.org",
        normalized_email="casey@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number=phone_number,
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    monkeypatch.setattr(service, "_check_cooldown", AsyncMock())
    monkeypatch.setattr(service._users, "get_by_phone", AsyncMock(return_value=user))
    challenge_id = await service.request_login(
        LoginPhoneOtpRequest(channel="phone", phone_number=phone_number),
        client_ip="127.0.0.1",
        request_id="phone-login-request",
    )
    delivered_code = "012345"
    challenge = await service._active_challenges.get_by_challenge_id(challenge_id)
    assert challenge is not None
    assert challenge.channel is OtpChannel.PHONE
    assert challenge.identity_digest == service._identity_digest(phone_number)
    assert await service._active_challenges.activate(
        challenge_id=challenge_id,
        generation=challenge.generation,
        user_id=user.id,
        otp_digest=service._otp_digest(challenge_id, user.id, delivered_code),
    )
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    record_login = AsyncMock(return_value=user)
    monkeypatch.setattr(service._users, "record_login", record_login)

    result_user, tokens, purpose = await service.verify_otp(
        challenge_id=challenge_id,
        code=delivered_code,
        client_ip="127.0.0.1",
        request_id="phone-login-verify",
        allowed_purposes=frozenset({OtpPurpose.LOGIN_PHONE}),
    )

    assert result_user.id == user.id
    assert purpose == OtpPurpose.LOGIN_PHONE.value
    assert record_login.await_args is not None
    assert record_login.await_args.kwargs["expected_phone_number"] == phone_number
    assert tokens is not None
    assert tokens.refresh_token


@pytest.mark.asyncio
async def test_refresh_rotates_token_digest_and_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    service = build_auth_service(database)
    now = utc_now()
    user = UserDocument(
        id=ObjectId(),
        email="customer@example.org",
        normalized_email="customer@example.org",
        full_name="Casey Customer",
        email_verified_at=now,
        phone_number="+447911123456",
        phone_verified_at=now,
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    original = await service._create_session(user)
    rotated = original.session.model_copy(
        update={
            "refresh_generation": 1,
            "refresh_token_digest": "a" * 64,
            "last_used_at": utc_now(),
        }
    )
    monkeypatch.setattr(
        service._sessions,
        "get",
        AsyncMock(return_value=original.session),
    )
    monkeypatch.setattr(service._users, "get", AsyncMock(return_value=user))
    monkeypatch.setattr(service, "_check_rate_limits", AsyncMock())
    rotate = AsyncMock(return_value=rotated)
    monkeypatch.setattr(service._sessions, "rotate", rotate)

    refreshed = await service.refresh(
        original.refresh_token,
        client_ip="127.0.0.1",
        request_id="refresh-request",
    )

    assert refreshed.refresh_token != original.refresh_token
    assert refreshed.session.refresh_generation == 1
    assert refreshed.session.identity_digest == original.session.identity_digest
    assert rotate.await_args is not None
    assert rotate.await_args.kwargs["generation"] == 0


@pytest.mark.asyncio
async def test_logout_revokes_session_and_records_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase()
    service = build_auth_service(database)
    session_id = ObjectId()
    user_id = ObjectId()
    revoke = AsyncMock(return_value=True)
    audit = AsyncMock()
    monkeypatch.setattr(service._sessions, "revoke", revoke)
    monkeypatch.setattr(service, "_audit_event", audit)

    await service.revoke_session(
        session_id,
        user_id=user_id,
        request_id="logout-request",
        client_ip="127.0.0.1",
    )

    revoke.assert_awaited_once_with(session_id, reason="logout")
    assert audit.await_args is not None
    assert audit.await_args.kwargs["event_type"] is AuthAuditEventType.SESSION_REVOKED


def test_otp_purpose_and_channel_are_explicit_enums() -> None:
    assert OtpChannel.PHONE.value == "phone"
    assert OtpPurpose.LOGIN_EMAIL.value == "login_email"
