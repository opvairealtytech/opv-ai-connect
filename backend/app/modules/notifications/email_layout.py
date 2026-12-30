"""Pure rendering for the transactional outboxes and both email OTP transports."""

from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from urllib.parse import quote, urlsplit

from app.modules.auth.models import OtpPurpose


@dataclass(frozen=True, slots=True)
class TransactionalEmail:
    subject: str
    text: str
    html: str
    reply_to: str | None = None


# Fixed copy keeps secrets out of inbox subjects and preview lines.
OTP_COPY = {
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
    OtpPurpose.CONTACT_EXISTING_EMAIL: (
        "Approve your email change",
        "Confirm the request from your current email address.",
        "Enter this code only if you asked to change your account email address.",
    ),
    OtpPurpose.CONTACT_NEW_EMAIL: (
        "Verify your new email address",
        "Confirm your new email address for OPV AI Connect.",
        "Enter this code to confirm that you can receive email at this address.",
    ),
}

_TABLE = 'role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"'


def deadline(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("An email deadline requires a time zone")
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def layout(
    *,
    heading: str,
    preview: str,
    intro: str,
    advice: str,
    support_email: str | None,
    section: str = "Account security",
    action: tuple[str, str] | None = None,
    code: str | None = None,
    expiry: str = "",
    subject: str | None = None,
) -> TransactionalEmail:
    # Keep the OTP in its original standalone third paragraph.
    parts = [f"OPV AI Connect | {heading}", intro]
    feature = ""
    if code:
        parts.append(code)
        feature = f"""
<table {_TABLE}><tr>
<td align="center" class="panel" bgcolor="#f8f6fc"
 style="padding:20px 4px;border:1px solid #ded5f0;border-radius:12px">
<div class="muted" style="font-size:14px;line-height:22px;color:#475467">
One-time code</div>
<div class="accent" dir="ltr" style="font:bold 36px/48px 'Courier New',monospace;
letter-spacing:5px;color:#5420d6;white-space:nowrap">{escape(code)}</div>
</td></tr></table>"""
    if action:
        label, target = action
        parsed = urlsplit(target)
        if parsed.scheme not in ("https", "http") or not parsed.hostname:
            raise ValueError("Invalid invitation link")
        parts.extend((label, target))
        feature = f"""
<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
<td bgcolor="#5420d6" style="border-radius:8px;mso-padding-alt:14px 24px">
<a href="{escape(target)}" style="display:inline-block;color:#ffffff;
background:#5420d6;border-radius:8px;padding:14px 24px;font-weight:bold;
line-height:22px;text-decoration:none">{escape(label)}</a></td></tr></table>"""
    if expiry:
        parts.append(expiry)
        feature += f"""
<p class="muted" style="margin:14px 0 0;color:#475467;
font-size:14px;line-height:22px">{escape(expiry)}</p>"""
    contact = support_email or "your organization administrator"
    display = escape(contact)
    # OTP mail stays link-free, including its support address.
    if support_email and not code:
        mailbox = quote(support_email, safe="@.+-_")
        display = (
            f'<a class="accent" href="mailto:{escape(mailbox)}" '
            'style="color:#5420d6;text-decoration:underline">'
            f"{display}</a>"
        )
    parts.extend((advice, f"For help or security concerns, contact {contact}."))
    body = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{escape(subject or heading)}</title>
<style>
@media only screen and (max-width:480px){{
.outer{{padding:12px 8px!important}}.inset{{padding:22px 18px!important}}
h1{{font-size:24px!important;line-height:30px!important}}
}}
@media (prefers-color-scheme:dark){{
.outer,body{{background:#100e1a!important}}
.card{{background:#201b30!important}}
.panel{{background:#302745!important;border-color:#56496b!important}}
.ink{{color:#faf8ff!important}}.muted{{color:#d6d1e3!important}}
.accent{{color:#d1bbff!important}}.line{{border-color:#514862!important}}
}}
</style></head>
<body style="margin:0;padding:0;background:#f8f6fc">
<div aria-hidden="true" style="display:none;max-height:0;overflow:hidden;
mso-hide:all">{escape(preview)}</div>
<table {_TABLE}><tr><td class="outer" align="center"
style="padding:36px 16px;background:#f8f6fc">
<!--[if mso]><table role="presentation" width="580"><tr><td><![endif]-->
<table {_TABLE} class="card" bgcolor="#ffffff" style="max-width:580px;
border-radius:16px;background:#ffffff;font:16px/26px Arial,Helvetica,sans-serif;
color:#101828;text-align:left;overflow-wrap:anywhere">
<tr><td class="inset line" style="padding:24px 36px;
border-bottom:1px solid #e5e1ed">
<strong class="ink" style="font-size:20px;letter-spacing:-0.5px;color:#270653">
<span class="accent" style="color:#5420d6">OPV</span> AI Connect</strong></td></tr>
<tr><td class="inset" style="padding:32px 36px">
<div class="accent" style="color:#5420d6;letter-spacing:1.4px;
text-transform:uppercase;font:bold 12px/18px Arial,sans-serif">{escape(section)}</div>
<h1 class="ink" style="margin:8px 0 14px;font-size:28px;line-height:35px;
letter-spacing:-0.6px;color:#101828">{escape(heading)}</h1>
<p class="muted" style="margin:0 0 24px;color:#344054">{escape(intro)}</p>
{feature}
<p class="ink" style="margin:24px 0 0;font-size:15px;line-height:24px;
color:#344054">{escape(advice)}</p></td></tr>
<tr><td class="inset muted line" style="padding:20px 36px 24px;
border-top:1px solid #e5e1ed;font-size:14px;line-height:22px;color:#475467;
word-break:break-word">For help or security concerns, contact {display}.</td></tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table></body></html>"""
    return TransactionalEmail(
        subject or heading, "\n\n".join(parts), body, support_email
    )


def otp_email(
    *,
    purpose: OtpPurpose,
    code: str,
    expires_at: datetime,
    support_email: str | None = None,
) -> TransactionalEmail:
    heading, preview, intro = OTP_COPY[purpose]
    return layout(
        subject=f"{heading} | OPV AI Connect",
        heading=heading,
        preview=preview,
        intro=intro,
        code=code,
        expiry=f"This code expires at {deadline(expires_at)}.",
        advice="Never share this code. If you did not request it, ignore this email.",
        support_email=support_email,
        section="Registration"
        if purpose == OtpPurpose.REGISTRATION_EMAIL
        else "Account security",
    )
