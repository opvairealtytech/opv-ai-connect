"""Transport outcomes are internal. A legacy successful send returns None."""

import asyncio
from collections.abc import Awaitable
from datetime import datetime, timedelta
from enum import StrEnum

from app.db.base import utc_now

SEND_TIMEOUT = 30


def can_send(lease_until: datetime | None, expires_at: datetime) -> bool:
    now = utc_now()
    return (
        lease_until is not None
        and lease_until > now + timedelta(seconds=SEND_TIMEOUT)
        and expires_at > now
    )


class DeliveryOutcome(StrEnum):
    ACCEPTED = "accepted"
    RETRYABLE = "retryable_failure"
    PERMANENT = "permanent_failure"
    AMBIGUOUS = "ambiguous_submission"
    CONFIGURATION = "configuration_failure"


class DeliveryFailure(RuntimeError):
    def __init__(self, outcome: DeliveryOutcome) -> None:
        if outcome is DeliveryOutcome.ACCEPTED:
            raise ValueError("Acceptance is not a failure")
        self.outcome = outcome
        super().__init__(outcome.value)


async def submit(send: Awaitable[object], *, sms: bool) -> DeliveryOutcome:
    """Only an explicit known-safe rejection may trigger an SMS retry."""
    try:
        async with asyncio.timeout(SEND_TIMEOUT):
            await send
    except DeliveryFailure as failure:
        return failure.outcome
    except Exception:
        return DeliveryOutcome.AMBIGUOUS if sms else DeliveryOutcome.RETRYABLE
    return DeliveryOutcome.ACCEPTED


async def submit_with_reference(
    send: Awaitable[object],
    *,
    sms: bool,
) -> tuple[DeliveryOutcome, object | None]:
    """Submit and retain a provider acceptance reference from the transport."""
    try:
        async with asyncio.timeout(SEND_TIMEOUT):
            reference = await send
    except DeliveryFailure as failure:
        return failure.outcome, None
    except Exception:
        return (DeliveryOutcome.AMBIGUOUS if sms else DeliveryOutcome.RETRYABLE), None
    return DeliveryOutcome.ACCEPTED, reference
