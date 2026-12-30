from datetime import UTC, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from unittest.mock import patch

import pytest

from app.integrations.otp.providers import EmailOtpContext, SmtpEmailOtpProvider
from app.modules.auth.models import OtpPurpose
from app.modules.notifications.email_layout import OTP_COPY, otp_email
from app.modules.notifications.email_templates import (
    decode_email_payload,
    encode_email_payload,
    invitation_email,
    security_notification_email,
)
from scripts.preview_emails import examples, generate

WHEN = datetime(2032, 7, 3, 1, 2, 53, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def test_all_variants_have_accessible_alternatives_and_safe_preheaders() -> None:
    samples = examples()
    assert len(samples) == 9
    assert set(OTP_COPY) == {p for p in OtpPurpose if p.value.endswith("_email")}
    preheaders = set()
    for message in samples.values():
        html = message.html
        assert '<html lang="en">' in html and html.count("<h1 ") == 1
        assert html.count("<table ") == html.count('<table role="presentation"')
        assert "prefers-color-scheme:dark" in html and 'name="viewport"' in html
        assert all(
            x not in html.lower()
            for x in ("<img", "<script", "src=", "url(", "@import", "<form", "<iframe")
        )
        preview = html.split('mso-hide:all">')[1].split("</div>")[0]
        assert preview and "042618" not in preview and "preview-only" not in preview
        preheaders.add(preview)
        assert "support@example.org" in html and "support@example.org" in message.text
        assert "<" not in message.text and "OPV AI Connect" in message.text
        assert "042618" not in message.subject and "token=" not in message.subject
    assert len(preheaders) == 9


@pytest.mark.parametrize("purpose", list(OTP_COPY))
def test_exact_deadline_and_repeatable_otp(purpose: OtpPurpose) -> None:
    code = "001234"
    first = otp_email(purpose=purpose, code=code, expires_at=WHEN)
    assert first == otp_email(
        purpose=purpose, code=code, expires_at=WHEN.astimezone(UTC)
    )
    assert first.text.split("\n\n")[2] == code
    assert "36px" in first.html and "href=" not in first.html
    for content in (first.text, first.html):
        assert content.count(code) == 1
        assert "2032-07-02 19:32:53 UTC" in content
        assert "Never share" in content


def test_dynamic_content_and_single_invitation_link_are_safe() -> None:
    hostile = 'A & B <img src="x"> "quoted"'
    notice = security_notification_email(message=hostile, support_email=None)
    assert hostile in notice.text and escape(hostile) in notice.html
    assert "<img" not in notice.html
    link = 'https://example.invalid/accept-invitation#a=1&token="><svg>'
    invite = invitation_email(link=link, expires_at=WHEN, support_email=None)
    assert invite.text.count(link) == 1 and invite.html.count(escape(link)) == 1
    assert "<svg>" not in invite.html
    assert all("2032-07-02 19:32:53 UTC" in v for v in (invite.text, invite.html))
    with pytest.raises(ValueError):
        invitation_email(
            link="javascript:alert(1)", expires_at=WHEN, support_email=None
        )


def test_retry_payloads_round_trip_without_rerendering() -> None:
    for name, mail in examples().items():
        frozen = encode_email_payload(mail, event=name, metadata={})
        decoded = decode_email_payload(frozen, event=name, metadata_keys=frozenset())
        assert decoded == (mail, {})
        assert encode_email_payload(decoded[0], event=name, metadata={}) == frozen


@pytest.mark.asyncio
async def test_smtp_multipart_is_stable_without_network() -> None:
    provider = SmtpEmailOtpProvider(
        host="example.invalid",
        port=587,
        sender="sender@example.org",
        username=None,
        password=None,
    )
    context = EmailOtpContext(
        OtpPurpose.LOGIN_EMAIL, WHEN - timedelta(seconds=173), WHEN
    )
    with patch("app.integrations.otp.providers.smtplib.SMTP") as smtp:
        for _ in range(2):
            await provider.send(
                "test@example.org", "012345", idempotency_key="example", context=context
            )
        messages = smtp.return_value.__enter__.return_value.send_message.call_args_list
    first, second = (call.args[0] for call in messages)
    assert first.as_bytes() == second.as_bytes()
    assert [part.get_content_type() for part in first.iter_parts()] == [
        "text/plain",
        "text/html",
    ]
    assert all(
        "2032-07-02 19:32:53 UTC" in part.get_content() for part in first.iter_parts()
    )


def test_offline_gallery_is_deterministic(tmp_path: Path) -> None:
    with patch(
        "socket.socket.connect", side_effect=AssertionError("unexpected network")
    ):
        generate(tmp_path)
        gallery = (tmp_path / "index.html").read_bytes()
        generate(tmp_path)
        assert gallery == (tmp_path / "index.html").read_bytes()
        assert gallery.count(b"<iframe sandbox inert") == 9
        for name, email in examples().items():
            assert (tmp_path / f"{name}.html").read_text(encoding="utf-8") == email.html


def test_text_color_contrast() -> None:
    def luminance(color: str) -> float:
        rgb = [int(color[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [
            v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb
        ]
        return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))

    for background, foregrounds in (
        ("ffffff", ("5420d6", "475467", "344054", "101828", "270653")),
        ("f8f6fc", ("5420d6", "475467")),
        ("201b30", ("d1bbff", "faf8ff", "d6d1e3")),
        ("302745", ("d1bbff", "d6d1e3")),
    ):
        for foreground in foregrounds:
            low, high = sorted([luminance(background), luminance(foreground)])
            assert (high + 0.05) / (low + 0.05) >= 4.5
