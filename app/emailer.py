import html as _html

import httpx

from .config import settings


def send_email(to: str, subject: str, html: str) -> None:
    if not settings.resend_api_key:
        print(f"\n[DEV EMAIL] to={to} subject={subject}\n{html}\n")
        return
    r = httpx.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {settings.resend_api_key}"},
        json={"from": settings.email_from, "to": [to], "subject": subject, "html": html},
        timeout=15,
    )
    r.raise_for_status()


def brand_email(title: str, body_html: str) -> str:
    """Simple branded wrapper: cream page, linen card, deep olive text."""
    return f"""
<div style="background:#F8F5EF;padding:24px;font-family:Arial,Helvetica,sans-serif;color:#455440">
  <div style="max-width:480px;margin:0 auto;background:#E5DFD3;border-radius:16px;padding:28px">
    <img src="{settings.public_base_url}/static/logo-full-on-cream.png" alt="mpenziHazina" width="220" style="display:block;margin:0 auto 16px">
    <h2 style="margin:0 0 12px;font-weight:600">{_html.escape(title)}</h2>
    {body_html}
    <p style="font-size:12px;opacity:.75;margin-top:24px">mpenziHazina: Where generosity meets purpose.</p>
  </div>
</div>"""


def send_login_code(email: str, code: str) -> None:
    body = (
        '<p>Your login code is:</p>'
        f'<p style="font-size:32px;font-weight:700;letter-spacing:6px;margin:8px 0">{code}</p>'
        '<p>It works for 10 minutes. If you did not ask for it, you can ignore this email.</p>'
    )
    send_email(email, f"{code} is your mpenziHazina login code", brand_email("Your login code", body))


def send_invite(email: str, event_title: str, invited_by: str) -> None:
    body = (
        f"<p>{_html.escape(invited_by)} invited you to help manage "
        f"<b>{_html.escape(event_title)}</b> on mpenziHazina.</p>"
        "<p>Open the app and log in with this email address. The event will appear automatically.</p>"
    )
    send_email(email, f"You were invited to {event_title}", brand_email("You are invited", body))
