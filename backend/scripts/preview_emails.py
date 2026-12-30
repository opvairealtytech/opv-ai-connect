"""Build an offline review gallery from deterministic, fictional input only."""

from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path

from app.modules.notifications.email_layout import (
    OTP_COPY,
    TransactionalEmail,
    otp_email,
)
from app.modules.notifications.email_templates import (
    contact_change_email,
    invitation_acceptance_url,
    invitation_email,
    security_notification_email,
)


def examples() -> dict[str, TransactionalEmail]:
    start = datetime(2030, 5, 14, 9, 30, tzinfo=UTC)
    support = "support@example.org"
    emails = {
        purpose.value: otp_email(
            purpose=purpose,
            code="042618",
            expires_at=start + timedelta(seconds=120),
            support_email=support,
        )
        for purpose in OTP_COPY
    }
    for role in ("old", "new"):
        emails[f"contact_change_{role}"] = contact_change_email(
            recipient_role=role, support_email=support
        )
    emails["security_notice"] = security_notification_email(
        message="The email address on your OPV AI Connect account has changed.",
        support_email=support,
    )
    emails["organization_invitation"] = invitation_email(
        link=invitation_acceptance_url(
            origin="https://example.invalid",
            organization_id="fictional-studio",
            invitation_id="sample-invitation",
            token="preview-only",
        ),
        expires_at=start + timedelta(days=7),
        support_email=support,
    )
    return emails


_GALLERY = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OPV AI Connect | Transactional email review</title>
<style>
*{box-sizing:border-box}
body{margin:0;color:#101828;background:#f8f6fc;font:16px/1.5 Arial,sans-serif}
main{max-width:1440px;margin:auto;padding:36px 4vw}
header{border-bottom:1px solid #dcd6eb;padding-bottom:18px}
strong,small{color:#5420d6;font-weight:700}
h1{font-size:clamp(28px,4vw,44px);letter-spacing:-.04em;margin:10px 0}
p{margin:4px 0;color:#475467}
nav{display:flex;gap:12px;flex-wrap:wrap;align-items:center;padding:18px 0}
select{font:inherit;border:1px solid #b8adc9;border-radius:8px;color:#270653;
background:white;padding:10px;max-width:100%}
label{display:grid;gap:4px;font-size:14px;max-width:100%;font-weight:bold;
min-width:0;grid-template-columns:minmax(0,1fr)}
select{min-width:0}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,510px),1fr));
gap:24px}
article{min-width:0;border:1px solid #e1dcec;border-radius:14px;overflow:hidden;
background:white}
h2{font-size:17px;margin:4px 0 0}
div{padding:18px 22px}
article p{font-size:14px;margin:4px 0 0}
iframe{display:block;width:100%;border:0;height:694px;margin:auto;background:#f8f6fc}
pre{padding:18px;white-space:pre-wrap;overflow-wrap:anywhere;font:16px/1.65 monospace}
[hidden]{display:none}
</style></head>
<body><main><header><strong>OPV AI Connect &nbsp; / &nbsp; COM-5A</strong>
<h1>Transactional email review</h1>
<p>Offline samples for Alex Morgan &middot; Fictional data and inactive codes</p>
</header><nav aria-label="Preview settings">
<label>Message<select id="message"><option value="">All messages</option>
</select></label>
<label>Width<select id="size"><option value="100%">Fit panel</option>
<option value="375px">Mobile &middot; 375 px</option>
<option value="320px">Narrow &middot; 320 px</option></select></label>
<label>Appearance<select id="theme"><option>Light</option><option>Dark</option>
<option>Plain text</option></select></label></nav><section>"""

_CONTROLS = """</section></main><script>
const filter=document.querySelector('#message'), mode=document.querySelector('#theme'),
width=document.querySelector('#size'),cards=[...document.querySelectorAll('article')];
for(const card of cards){
  const source=card.querySelector('template').content.textContent;
  const doc=new DOMParser().parseFromString(source,'text/html');
  card.querySelector('p').textContent=doc.querySelector('[aria-hidden]').textContent;
  filter.add(new Option(card.querySelector('small').textContent,card.id));
}
function render(){
  for(const card of cards){
    card.hidden=!!filter.value && filter.value!==card.id;
    const frame=card.querySelector('iframe'),plain=mode.value==='Plain text';
    frame.hidden=plain;
    card.querySelector('pre').hidden=!plain;
    frame.style.maxWidth=width.value;
    if(!plain && !card.hidden){
      frame.srcdoc=card.querySelector('template').content.textContent.replace(
        '@media (prefers-color-scheme:dark)',mode.value==='Dark'?
        '@media all':'@media not all');
    }
  }
}
for(const control of [filter,mode,width]) control.onchange=render;
render();
</script></body></html>"""


_LABELS = {
    "registration_email": "Registration code",
    "login_email": "Sign-in code",
    "step_up_email": "Step-up verification",
    "contact_existing_email": "Email change approval (current address)",
    "contact_new_email": "Email verification (new address)",
    "contact_change_old": "Change notice (previous address)",
    "contact_change_new": "Change notice (new address)",
    "security_notice": "Security notice",
    "organization_invitation": "Organization invitation",
}


def generate(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    cards = []
    for index, (name, email) in enumerate(examples().items(), 1):
        (folder / f"{name}.html").write_text(email.html, encoding="utf-8")
        title = _LABELS[name]
        cards.append(
            f'<article id="{name}"><div><small>{index:02} / {title}</small>'
            f"<h2>{escape(email.subject)}</h2><p></p></div>"
            f"<template>{escape(email.html)}</template>"
            f'<iframe sandbox inert title="{title} preview"></iframe>'
            f"<pre hidden>{escape(email.text)}</pre></article>"
        )
    (folder / "index.html").write_text(
        _GALLERY + "".join(cards) + _CONTROLS, encoding="utf-8"
    )


if __name__ == "__main__":
    generate(Path(__file__).resolve().parents[1] / "previews" / "com5a")
