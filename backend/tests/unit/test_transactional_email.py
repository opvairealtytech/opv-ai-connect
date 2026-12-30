import hashlib
import json
import secrets
import ssl
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError

from app.core.config import (
    RESEND_ADDRESS,
    InvitationWorkerSettings,
    NotificationWorkerSettings,
    Settings,
)
from app.db.base import utc_now
from app.integrations.delivery import DeliveryFailure, DeliveryOutcome, submit
from app.integrations.resend import ResendTransport
from app.modules.notifications.email_templates import (
    contact_change_email,
    decode_email_payload,
    encode_email_payload,
    invitation_acceptance_url,
    invitation_email,
)
from app.modules.notifications.providers import ResendNotificationProvider
from scripts import notification_worker as notification_launcher


def _key() -> SecretStr:
    return SecretStr("re_" + secrets.token_urlsafe(24))


def test_email_templates_are_complete_safe_and_purpose_specific() -> None:
    support = "security@example.org"
    old = contact_change_email(recipient_role="old", support_email=support)
    new = contact_change_email(recipient_role="new", support_email=support)
    assert old.subject == "Your email address was changed"
    assert "associated with the account before the change" in old.text
    assert "verified and associated with the account" in new.text
    assert old.reply_to == support
    assert "mailto:security@example.org" in old.html
    assert "<img" not in old.html.lower()

    now = utc_now()
    link = invitation_acceptance_url(
        origin="https://app.example.org",
        organization_id="a" * 24,
        invitation_id="b" * 24,
        token="opaque_token",
    )
    invitation = invitation_email(
        link=link,
        expires_at=now + timedelta(days=7),
        support_email=support,
    )
    assert invitation.subject == "You're invited to join OPV AI Connect"
    assert link in invitation.text
    assert "https://app.example.org/accept-invitation#" in invitation.html
    assert "tracking" not in invitation.html.lower()
    assert "src=" not in invitation.html.lower()


def test_encrypted_email_payload_round_trips_exact_content() -> None:
    email = contact_change_email(recipient_role="new", support_email=None)
    stored = encode_email_payload(
        email,
        event="contact_change",
        metadata={"recipient_role": "new"},
    )
    decoded = decode_email_payload(
        stored,
        event="contact_change",
        metadata_keys=frozenset({"recipient_role"}),
    )
    assert decoded == (email, {"recipient_role": "new"})
    assert (
        decode_email_payload(
            stored,
            event="organization_invitation",
            metadata_keys=frozenset({"token"}),
        )
        is None
    )


def test_transactional_worker_settings_are_separate_and_mock_by_default() -> None:
    notification = NotificationWorkerSettings(_env_file=None)
    invitation = InvitationWorkerSettings(_env_file=None)
    api = Settings(_env_file=None)
    assert notification.notification_email_provider == "mock"
    assert invitation.invitation_email_provider == "mock"
    assert not hasattr(api, "notification_resend_api_key")
    assert not hasattr(api, "invitation_resend_api_key")
    with pytest.raises(ValidationError, match="Mock notification"):
        NotificationWorkerSettings.model_validate({"environment": "production"})
    with pytest.raises(ValidationError, match="Mock invitation"):
        InvitationWorkerSettings.model_validate({"environment": "staging"})


def test_transactional_resend_requires_worker_scoped_recipient_and_support() -> None:
    notification = NotificationWorkerSettings.model_validate(
        {
            "environment": "development",
            "transactional_support_email": "security@example.org",
            "notification_email_provider": "resend",
            "notification_resend_api_key": _key(),
            "notification_resend_allowed_recipients": ("pilot@example.org",),
        }
    )
    invitation = InvitationWorkerSettings.model_validate(
        {
            "environment": "development",
            "transactional_support_email": "security@example.org",
            "invitation_email_provider": "resend",
            "invitation_resend_api_key": _key(),
            "invitation_resend_allowed_recipients": ("pilot@example.org",),
        }
    )
    assert "notification_resend_api_key" not in repr(notification)
    assert "invitation_resend_api_key" not in repr(invitation)
    assert "notification_resend_api_key" not in notification.model_dump()

    for overrides in (
        {"transactional_support_email": None},
        {"notification_resend_allowed_recipients": ()},
        {"notification_resend_allowed_recipients": ("*@example.org",)},
        {"notification_resend_allowed_recipients": ("Pilot@example.org",)},
        {
            "notification_resend_allowed_recipients": (
                "first@example.org",
                "second@example.org",
            )
        },
    ):
        values: dict[str, object] = {
            "environment": "development",
            "transactional_support_email": "security@example.org",
            "notification_email_provider": "resend",
            "notification_resend_api_key": _key(),
            "notification_resend_allowed_recipients": ("pilot@example.org",),
        }
        values.update(overrides)
        with pytest.raises(ValidationError):
            NotificationWorkerSettings.model_validate(values)


@pytest.mark.asyncio
async def test_resend_notification_uses_tls_allowlist_and_stable_request() -> None:
    now = utc_now()
    recipient = "pilot@example.org"
    support = "security@example.org"
    logical_id = "notification-" + secrets.token_urlsafe(24)
    email = invitation_email(
        link="https://app.example.org/accept-invitation#token=opaque",
        expires_at=now + timedelta(days=7),
        support_email=support,
    )
    provider = ResendNotificationProvider(
        ResendTransport(
            _key(),
            timeout=8,
            allowed_recipients=(recipient,),
        ),
        expected_reply_to=support,
    )
    with patch("app.integrations.resend.HTTPSConnection") as https:
        response = https.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = json.dumps({"id": str(uuid4())}).encode()
        await provider.send(
            "email",
            recipient,
            email.text,
            idempotency_key=logical_id,
            email=email,
            logical_created_at=now,
            expires_at=now + timedelta(days=7),
        )
        await provider.send(
            "email",
            recipient,
            email.text,
            idempotency_key=logical_id,
            email=email,
            logical_created_at=now,
            expires_at=now + timedelta(days=7),
        )

        assert https.call_args.args == ("api.resend.com",)
        tls = https.call_args.kwargs["context"]
        assert tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED
        request = https.return_value.request.call_args
        assert request.args == ("POST", "/emails")
        payload = json.loads(request.kwargs["body"])
        assert payload["from"] == f"OPV AI Connect <{RESEND_ADDRESS}>"
        assert payload["to"] == [recipient]
        assert payload["reply_to"] == support
        assert payload["text"] == email.text
        assert payload["html"] == email.html
        assert (
            request.kwargs["headers"]["Idempotency-Key"]
            == hashlib.sha256(logical_id.encode()).hexdigest()
        )
        requests = https.return_value.request.call_args_list
        assert len(requests) == 2 and requests[0] == requests[1]


@pytest.mark.asyncio
async def test_resend_refuses_unapproved_or_expired_submission_before_network() -> None:
    now = utc_now()
    email = contact_change_email(
        recipient_role="new",
        support_email="security@example.org",
    )
    provider = ResendNotificationProvider(
        ResendTransport(
            _key(),
            timeout=8,
            allowed_recipients=("pilot@example.org",),
        ),
        expected_reply_to="security@example.org",
    )
    with patch("app.integrations.resend.HTTPSConnection") as https:
        with pytest.raises(DeliveryFailure) as denied:
            await provider.send(
                "email",
                "other@example.org",
                email.text,
                idempotency_key="not-allowed",
                email=email,
                logical_created_at=now,
                expires_at=now + timedelta(hours=1),
            )
        assert denied.value.outcome is DeliveryOutcome.PERMANENT
        with pytest.raises(DeliveryFailure) as stale:
            await provider.send(
                "email",
                "pilot@example.org",
                email.text,
                idempotency_key="past-retention",
                email=email,
                logical_created_at=now - timedelta(hours=24),
                expires_at=now + timedelta(days=1),
            )
        assert stale.value.outcome is DeliveryOutcome.PERMANENT
        https.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        (302, DeliveryOutcome.CONFIGURATION),
        (400, DeliveryOutcome.PERMANENT),
        (408, DeliveryOutcome.AMBIGUOUS),
        (500, DeliveryOutcome.RETRYABLE),
    ],
)
async def test_resend_outcomes_preserve_safe_retry_classification(
    status: int, outcome: DeliveryOutcome
) -> None:
    now = utc_now()
    support = "security@example.org"
    email = contact_change_email(recipient_role="old", support_email=support)
    provider = ResendNotificationProvider(
        ResendTransport(
            _key(),
            timeout=8,
            allowed_recipients=("pilot@example.org",),
        ),
        expected_reply_to=support,
    )
    with patch("app.integrations.resend.HTTPSConnection") as https:
        response = https.return_value.getresponse.return_value.__enter__.return_value
        response.status = status
        response.read.return_value = b"{}"
        result = await submit(
            provider.send(
                "email",
                "pilot@example.org",
                email.text,
                idempotency_key="stable-notification",
                email=email,
                logical_created_at=now,
                expires_at=now + timedelta(hours=1),
            ),
            sms=False,
        )
    assert result is outcome


@pytest.mark.asyncio
async def test_development_resend_worker_requires_selected_one_shot_before_connect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = NotificationWorkerSettings.model_validate(
        {
            "environment": "development",
            "auth_enabled": True,
            "auth_jwt_secret": SecretStr("j" * 40),
            "auth_otp_secret": SecretStr("o" * 40),
            "auth_delivery_encryption_key": SecretStr(
                Fernet.generate_key().decode("ascii")
            ),
            "mongodb_enabled": True,
            "NOTIFICATION_WORKER_MONGODB_URI": SecretStr(
                "mongodb://127.0.0.1:27018/?tls=true"
            ),
            "notification_email_provider": "resend",
            "notification_resend_api_key": _key(),
            "notification_resend_allowed_recipients": ("pilot@example.org",),
            "transactional_support_email": "security@example.org",
        }
    )
    monkeypatch.setattr(
        notification_launcher,
        "MongoDatabase",
        lambda settings: pytest.fail("worker connected before one-shot approval"),
    )
    with pytest.raises(SystemExit, match="--resend-once"):
        await notification_launcher.run_worker(settings)
