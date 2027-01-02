"""Branded transactional email templates for OTPs and security notices."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from urllib.parse import quote

from app.auth.models import OtpPurpose


@dataclass(frozen=True, slots=True)
class RenderedEmail:
    subject: str
    text: str
    html: str


_OTP_COPY: dict[OtpPurpose, tuple[str, str, str]] = {
    OtpPurpose.REGISTRATION_EMAIL: (
        "Verify your email address",
        "Finish the email step of your OPV AI Connect registration.",
        "Enter this code on the registration screen to verify your email address.",
    ),
    OtpPurpose.LOGIN_EMAIL: (
        "Your sign-in code",
        "Use this one-time code to sign in to OPV AI Connect.",
        "Enter this code on the sign-in screen to access your account.",
    ),
    OtpPurpose.STEP_UP_EMAIL: (
        "Confirm your identity",
        "An additional security check is required to continue.",
        "Return to OPV AI Connect and enter this code to continue your request.",
    ),
    OtpPurpose.CONTACT_CHANGE_EMAIL: (
        "Verify your new email address",
        "Confirm your new email address for OPV AI Connect.",
        "Enter this code to confirm that you can receive email at this address.",
    ),
}

_SECURITY_NOTICES: dict[str, tuple[str, str, str]] = {
    "email_changed_old": (
        "Your email address was changed",
        "Your previous email address has been removed from the account.",
        "This email address was associated with your OPV AI Connect account "
        "before the change. It is no longer the sign-in address for that account.",
    ),
    "email_changed_new": (
        "Your email address was changed",
        "Your new email address is ready to use for sign-in.",
        "This email address was verified and associated with your OPV AI Connect "
        "account. Use this address the next time you sign in.",
    ),
    "mobile_changed": (
        "Your mobile number was changed",
        "Your verified mobile number has been updated.",
        "The mobile number on your OPV AI Connect account changed. "
        "Other active sessions were signed out as a precaution.",
    ),
    "session_revoked": (
        "A session was signed out",
        "A session was ended from your account settings.",
        "A session on your OPV AI Connect account was signed out.",
    ),
    "logout_all": (
        "Your sessions were signed out",
        "A request to sign out across sessions was completed.",
        "OPV AI Connect completed a request to sign out across your active sessions.",
    ),
    "refresh_reuse": (
        "We ended a session for your security",
        "A session was closed after an unexpected sign-in request.",
        "We detected a repeated request to renew a session and signed it out. "
        "Review your remaining sessions and sign out any you do not recognize.",
    ),
}

_TABLE = 'role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"'


def _format_utc(value: datetime) -> str:
    dt = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _render_layout(
    *,
    heading: str,
    preview: str,
    intro: str,
    advice: str,
    support_email: str | None,
    code: str | None = None,
    expiry: str = "",
) -> RenderedEmail:
    parts = [f"OPV AI Connect | {heading}", intro]
    feature = ""
    if code:
        parts.append(code)
        feature = (
            f"<table {_TABLE}><tr>"
            '<td align="center" bgcolor="#f8f6fc" '
            'style="padding:20px 4px;border:1px solid #ded5f0;border-radius:12px">'
            '<div style="font-size:14px;line-height:22px;color:#475467">'
            "One-time code</div>"
            '<div dir="ltr" style="font:bold 36px/48px \'Courier New\',monospace;'
            f'letter-spacing:5px;color:#5420d6;white-space:nowrap">{escape(code)}</div>'
            "</td></tr></table>"
        )
    if expiry:
        parts.append(expiry)
        feature += (
            '<p style="margin:14px 0 0;color:#475467;font-size:14px;line-height:22px">'
            f"{escape(expiry)}</p>"
        )

    contact = support_email or "OPV AI Connect support"
    contact_html = escape(contact)
    if support_email and not code:
        mailbox = quote(support_email, safe="@.+-_")
        contact_html = (
            f'<a href="mailto:{escape(mailbox)}" '
            f'style="color:#5420d6;text-decoration:underline">{contact_html}</a>'
        )
    parts.extend((advice, f"For help or security concerns, contact {contact}."))

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(heading)}</title></head>
<body style="margin:0;padding:0;background:#f4f4f8;
font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;color:#101828">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(preview)}</div>
<table {_TABLE} bgcolor="#f4f4f8"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
 style="max-width:560px;background:#ffffff;border:1px solid #e4e7ec;border-radius:16px">
<tr><td style="padding:28px 28px 24px">
<p style="margin:0 0 8px;font-size:12px;font-weight:700;letter-spacing:0.08em;
text-transform:uppercase;color:#5420d6">OPV AI Connect</p>
<h1 style="margin:0 0 12px;font-size:22px;line-height:30px;color:#101828">
{escape(heading)}</h1>
<p style="margin:0 0 20px;font-size:15px;line-height:24px;color:#344054">
{escape(intro)}</p>
{feature}
<p style="margin:20px 0 8px;font-size:14px;line-height:22px;color:#475467">
{escape(advice)}</p>
<p style="margin:0;font-size:13px;line-height:20px;color:#667085">
For help or security concerns, contact {contact_html}.</p>
</td></tr></table>
</td></tr></table></body></html>"""

    return RenderedEmail(subject=heading, text="\n\n".join(parts), html=html)


def render_otp_email(
    *,
    purpose: OtpPurpose,
    code: str,
    expires_at: datetime,
    support_email: str | None,
) -> RenderedEmail:
    heading, preview, intro = _OTP_COPY[purpose]
    return _render_layout(
        heading=heading,
        preview=preview,
        intro=intro,
        advice=(
            "Do not share this code with anyone. OPV AI Connect will never ask "
            "for it outside the sign-in or verification screen."
        ),
        support_email=support_email,
        code=code,
        expiry=f"This code expires at {_format_utc(expires_at)}.",
    )


def render_security_notice_email(
    *,
    event: str,
    support_email: str | None,
) -> RenderedEmail:
    heading, preview, intro = _SECURITY_NOTICES[event]
    return _render_layout(
        heading=heading,
        preview=preview,
        intro=intro,
        advice=(
            "If you did not make this change or do not recognize this activity, "
            "contact support immediately."
        ),
        support_email=support_email,
    )
