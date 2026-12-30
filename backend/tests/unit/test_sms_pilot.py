import getpass
import os
import subprocess
import sys
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import phonenumbers
import pytest

from scripts import sms_pilot as sms


def mobile() -> str:
    number = phonenumbers.example_number_for_type(
        "IN", phonenumbers.PhoneNumberType.MOBILE
    )
    assert number
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


@pytest.mark.parametrize("approval", ["", "SEND ONE 2FACTOR SMS"])
def test_worker_requires_confirmation_and_scopes_delivery(approval: str) -> None:
    challenge = "a" * 32
    stream = StringIO(mobile() + "\n" + challenge + "\n")
    with (
        patch.object(sms, "configure"),
        patch.object(sys, "platform", "win32"),
        patch.object(sys, "stdin", stream),
        patch.object(sys, "__stdin__", stream),
        patch.object(
            getpass, "getpass", side_effect=[approval, "synthetic_test_only_123"]
        ),
        patch.object(sms, "run_worker", new_callable=AsyncMock) as send,
        patch.dict(
            os.environ,
            {
                "ENVIRONMENT": "development",
                "AUTH_SMS_PROVIDER": "2factor_custom_live",
                "AUTH_SMS_ALLOWED_COUNTRIES": '["IN"]',
                "AUTH_SMS_CIRCUIT_BREAKER_ENABLED": "true",
            },
            clear=False,
        ),
    ):
        if not approval:
            with pytest.raises(RuntimeError):
                sms.worker()
            send.assert_not_called()
            return
        sms.worker()
        send.assert_awaited_once()
        settings = send.call_args.args[0]
        assert settings.twofactor_allowed_numbers == (mobile(),)
        assert settings.twofactor_template_name == "OPV_PRORTAL"
        assert send.call_args.kwargs == {"twofactor_challenge_id": challenge}


def test_missing_verified_mobile_stops_before_worker() -> None:
    api, db = MagicMock(), MagicMock()
    db.users.find_one.return_value = None
    with (
        patch.object(sms, "secret", side_effect=[mobile(), "invalid"]),
        patch("builtins.input", return_value="BEARER"),
        patch.object(subprocess, "Popen") as start,
        pytest.raises(RuntimeError),
    ):
        sms.run(api, db)
    start.assert_not_called()
    api.post.assert_not_called()


def test_email_worker_exact_recipient_one_attempt() -> None:
    from app.core.config import RESEND_ADDRESS

    challenge = "e" * 32
    stream = StringIO("pilot@example.org\n" + challenge + "\n")
    with (
        patch.object(sms, "configure"),
        patch.object(sys, "stdin", stream),
        patch.object(sys, "__stdin__", stream),
        patch.object(
            getpass, "getpass", side_effect=["SEND ONE EMAIL", "re_" + "t" * 20]
        ),
        patch.object(sms, "run_worker", new_callable=AsyncMock) as send,
        patch.dict(
            os.environ,
            {
                "AUTH_EMAIL_PROVIDER": "resend",
                "AUTH_EMAIL_FROM": RESEND_ADDRESS,
                "AUTH_SMS_PROVIDER": "disabled",
            },
        ),
    ):
        sms.worker(mail=True)
        send.assert_awaited_once()
        settings = send.call_args.args[0]
        assert settings.resend_allowed_recipients == ("pilot@example.org",)
        assert settings.auth_delivery_max_attempts == 1
        assert send.call_args.kwargs == {"resend_challenge_id": challenge}


@pytest.mark.parametrize(
    "stop", ["none", "worker", "email", "cleanup", "replay", "quota"]
)
def test_fresh_sequence(stop: str, capsys: pytest.CaptureFixture[str]) -> None:
    api, db = MagicMock(), MagicMock()
    address = "pilot@example.org"
    values = [
        mobile(),
        address,
        address,
        mobile(),
        "First",
        "Last",
        "https://example.org",
        "012345",
        "654321",
    ]
    db.users.find_one.side_effect = [None, {"_id": 1}, {"_id": 1}]
    db.auth_rate_limits.find.side_effect = [
        [],
        []
        if stop == "quota"
        else [{"scope": scope, "count": 1} for scope in sms.SCOPES],
    ]
    if stop == "cleanup":
        db.auth_otp_delivery_outbox.find_one.side_effect = [True, None]
    mail, phone = MagicMock(), MagicMock()
    for proc in (mail, phone):
        proc.__enter__.return_value = proc
        proc.poll.return_value = None
        proc.stdin = StringIO()
        proc.wait.return_value = 0
    if stop == "worker":
        phone.poll.return_value = 1

    def response(status: int, **body: str) -> MagicMock:
        result = MagicMock(status_code=status)
        result.json.return_value = body
        return result

    api.post.side_effect = [
        response(202, challenge_id="e" * 32),
        response(
            400 if stop == "email" else 200,
            onboarding_status="pending_phone_verification",
            access_token="private-token",
        ),
        response(202, challenge_id="s" * 32),
        response(200, onboarding_status="completed"),
        response(200 if stop == "replay" else 401),
    ]
    with (
        patch.object(sms, "secret", side_effect=values),
        patch("builtins.input", return_value="ACCEPT"),
        patch.object(sms, "ready_worker", side_effect=[mail, phone]),
    ):
        if stop == "none":
            sms.run(api, db, fresh=True)
        else:
            expected = {
                "worker": "SMS worker setup",
                "email": "Email OTP verification",
                "cleanup": "Email submission status",
                "replay": "Replay rejection",
                "quota": "SMS quota accounting",
            }
            with pytest.raises(sms.PilotFailure, match=expected[stop]):
                sms.run(api, db, fresh=True)
    assert api.post.call_count == {"worker": 0, "cleanup": 1, "email": 2}.get(stop, 5)
    assert mail.stdin.getvalue() == ("" if stop == "worker" else "e" * 32 + "\n")
    if stop in ("worker", "cleanup", "email"):
        assert phone.stdin.getvalue() == ""
    else:
        assert phone.stdin.getvalue() == "s" * 32 + "\n"
        assert api.post.call_args_list[2].kwargs["headers"] == {
            "Authorization": "Bearer private-token"
        }
        assert api.post.call_args_list[3] == api.post.call_args_list[4]
    output = capsys.readouterr().out
    assert not any(
        v in output for v in [address, mobile(), "private-token", "012345", "654321"]
    )


def test_mismatched_confirmation_never_requests_otp() -> None:
    api = MagicMock()
    with (
        patch.object(
            sms,
            "secret",
            side_effect=[mobile(), "a@example.org", "b@example.org", KeyboardInterrupt],
        ),
        pytest.raises(KeyboardInterrupt),
    ):
        sms.run(api, MagicMock(), fresh=True)
    api.post.assert_not_called()


def test_mobile_corrections_are_local_and_hidden(
    capsys: pytest.CaptureFixture[str],
) -> None:
    number = mobile()
    invalid = [
        "",
        number[3:],
        number[1:],
        number[:3] + " " + number[3:],
        number[:3] + "-" + number[3:],
        "+915" + number[4:],
        number + "0",
        number[:-1],
    ]
    api = MagicMock()
    with (
        patch.object(sys.stdin, "isatty", return_value=True),
        patch.object(sys.stdout, "isatty", return_value=True),
        patch.object(getpass, "getpass", side_effect=[*invalid, "  " + number + "\t"]),
        patch.object(sms, "registration", side_effect=KeyboardInterrupt) as collect,
        patch.object(sms, "ready_worker") as worker,
        pytest.raises(KeyboardInterrupt),
    ):
        sms.run(api, MagicMock(), fresh=True)
    collect.assert_called_once_with(number)
    api.post.assert_not_called()
    worker.assert_not_called()
    output = capsys.readouterr().out
    assert "+91XXXXXXXXXX" in output
    assert output.count("Invalid approved mobile") == len(invalid)
    assert number not in output


def test_correct_registration_fields_and_match_both_recipients(
    capsys: pytest.CaptureFixture[str],
) -> None:
    address = "pilot@example.org"
    with (
        patch.object(
            sms,
            "secret",
            side_effect=[
                "INVALID",
                "Pilot@example.org",
                " " + address + " ",
                "other@example.org",
                address,
                "+910000000000",
                " " + mobile() + " ",
                " ",
                "First",
                "Last",
                "invalid",
                "https://example.org",
            ],
        ),
        patch("builtins.input", return_value="ACCEPT"),
    ):
        details = sms.registration(mobile())
    assert details.email == address and details.phone_number == mobile()
    output = capsys.readouterr().out
    assert output.count("entries differ") == 2
    assert address not in output and mobile() not in output


def test_otp_failure_is_sanitized_and_never_reprompted() -> None:
    api = MagicMock()
    api.post.side_effect = ValueError("private-token 012345")
    with (
        patch.object(
            sms, "secret", side_effect=[mobile(), "a" * 32, "012345"]
        ) as hidden,
        patch("builtins.input", return_value="EMAIL"),
        patch.object(sms, "ready_worker") as worker,
        pytest.raises(sms.PilotFailure) as failure,
    ):
        sms.run(api, MagicMock())
    assert str(failure.value) == "Existing registration input or verification failed."
    assert hidden.call_count == 3
    api.post.assert_called_once()
    worker.assert_not_called()
