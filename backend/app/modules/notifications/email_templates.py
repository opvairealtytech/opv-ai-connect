from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from urllib.parse import quote

from app.modules.notifications.email_layout import (
    TransactionalEmail as TransactionalEmail,
)
from app.modules.notifications.email_layout import (
    deadline,
    layout,
)


def contact_change_email(
    *, recipient_role: str, support_email: str | None
) -> TransactionalEmail:
    if recipient_role == "old":
        detail = (
            "This email address was associated with the account before the change. "
            "It is no longer the sign-in address for that account."
        )
        preview = "Your previous email address has been removed from the account."
    elif recipient_role == "new":
        detail = (
            "This email address was verified and associated with the account. "
            "Use this address the next time you sign in."
        )
        preview = "Your new email address is ready to use for sign-in."
    else:
        raise ValueError("Invalid contact-change notification role")
    return layout(
        heading="Your email address was changed",
        preview=preview,
        intro=detail,
        advice="If you did not make this change, contact support immediately.",
        support_email=support_email,
    )


# Only server-selected events can supply account security copy.
ACCOUNT_NOTICES = {
    "mobile_changed": (
        "Your mobile number was changed",
        "Your verified mobile number has been updated.",
        "The mobile number on your OPV AI Connect account changed. "
        "Your sessions were signed out as a precaution.",
    ),
    "session_revoked": (
        "A session was signed out",
        "A session was ended from your account settings.",
        "A session on your OPV AI Connect account was signed out.",
    ),
    "logout_all": (
        "Your sessions were signed out",
        "A request to sign out across sessions was completed.",
        "OPV AI Connect completed a request to sign out across your sessions.",
    ),
    "refresh_reuse": (
        "We ended a session for your security",
        "A session was closed after an unexpected sign-in request.",
        "We detected a repeated request to renew a session and signed it out. "
        "Review your remaining sessions and sign out any you do not recognize.",
    ),
}


def account_notice_email(
    *, event: str, support_email: str | None
) -> TransactionalEmail:
    heading, preview, intro = ACCOUNT_NOTICES[event]
    return layout(
        heading=heading,
        preview=preview,
        intro=intro,
        advice="If you do not recognize this activity, contact support immediately.",
        support_email=support_email,
    )


def security_notification_email(
    *, message: str, support_email: str | None
) -> TransactionalEmail:
    return layout(
        heading="Security notice for your account",
        preview="Review this update to your OPV AI Connect account.",
        intro=message,
        advice="If you do not recognize this activity, contact support immediately.",
        support_email=support_email,
    )


def invitation_email(
    *,
    link: str,
    expires_at: datetime,
    support_email: str | None,
) -> TransactionalEmail:
    return layout(
        section="Organization invitation",
        heading="You're invited to join OPV AI Connect",
        preview="Review your invitation and accept it before the deadline.",
        intro="An administrator invited you to join their organization.",
        expiry=f"Accept this invitation by {deadline(expires_at)}.",
        advice="If you were not expecting this invitation, you can ignore this email.",
        support_email=support_email,
        action=("Review invitation", link),
    )


def invitation_acceptance_url(
    *, origin: str, organization_id: str, invitation_id: str, token: str
) -> str:
    return (
        f"{origin}/accept-invitation#organization_id={quote(organization_id, safe='')}"
        f"&invitation_id={quote(invitation_id, safe='')}&token={quote(token, safe='')}"
    )


def encode_email_payload(
    email: TransactionalEmail,
    *,
    event: str,
    metadata: dict[str, str],
) -> str:
    return json.dumps(
        {
            "version": 1,
            "event": event,
            "subject": email.subject,
            "text": email.text,
            "html": email.html,
            "reply_to": email.reply_to,
            **metadata,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def decode_email_payload(
    value: str, *, event: str, metadata_keys: frozenset[str]
) -> tuple[TransactionalEmail, dict[str, str]] | None:
    try:
        payload: Any = json.loads(value)
    except (ValueError, RecursionError):
        return None
    expected_keys = {
        "version",
        "event",
        "subject",
        "text",
        "html",
        "reply_to",
        *metadata_keys,
    }
    if (
        not isinstance(payload, dict)
        or set(payload) != expected_keys
        or payload.get("version") != 1
        or payload.get("event") != event
        or not isinstance(payload.get("subject"), str)
        or not 1 <= len(payload["subject"]) <= 160
        or not isinstance(payload.get("text"), str)
        or not isinstance(payload.get("html"), str)
        or len(payload["text"]) > 20000
        or len(payload["html"]) > 40000
        or (
            payload.get("reply_to") is not None
            and not isinstance(payload.get("reply_to"), str)
        )
        or any(not isinstance(payload.get(key), str) for key in metadata_keys)
    ):
        return None
    return (
        TransactionalEmail(
            subject=payload["subject"],
            text=payload["text"],
            html=payload["html"],
            reply_to=payload["reply_to"],
        ),
        {key: payload[key] for key in metadata_keys},
    )
