"""Transactional SMTP email service and ProofForge HTML email templates."""

from __future__ import annotations

import html
import os
import smtplib
from email.message import EmailMessage
from email.utils import formataddr


def smtp_is_configured() -> bool:
    """Return True when SMTP_HOST is configured in the environment."""
    return bool(os.getenv("SMTP_HOST", "").strip())


def _smtp_settings() -> dict[str, str | int | bool]:
    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "587"))
    username = (os.getenv("SMTP_USERNAME") or os.getenv("SMTP_USER") or "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    from_email = (os.getenv("EMAIL_FROM") or os.getenv("SMTP_FROM") or username or "noreply@proofforge.local").strip()
    from_name = os.getenv("EMAIL_FROM_NAME", "ProofForge").strip() or "ProofForge"
    use_tls = os.getenv("SMTP_USE_TLS", "true").strip().lower() != "false"
    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "from_email": from_email,
        "from_name": from_name,
        "use_tls": use_tls,
    }


def _wrap_html(title: str, body_html: str) -> str:
    safe_title = html.escape(title)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>{safe_title}</title>
</head>
<body style="margin:0;padding:0;background-color:#0D0F12;color:#F5F7FA;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#0D0F12;padding:32px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px;background-color:#171B21;border:1px solid #282E36;border-radius:16px;overflow:hidden;">
          <tr>
            <td style="padding:24px 28px;border-bottom:1px solid #282E36;">
              <span style="font-size:15px;font-weight:700;letter-spacing:0.08em;color:#F5F7FA;">PROOF<span style="color:#10A37F;">FORGE</span></span>
            </td>
          </tr>
          <tr>
            <td style="padding:28px;">
              {body_html}
            </td>
          </tr>
          <tr>
            <td style="padding:18px 28px;border-top:1px solid #282E36;font-size:12px;color:#9AA4B2;line-height:1.5;">
              This is an automated security email from ProofForge. Never share verification codes or reset links with anyone.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def send_email(recipient: str, subject: str, text_body: str, html_body: str) -> tuple[bool, str | None]:
    """Send a multipart plain-text + HTML email via SMTP. Never fakes delivery."""
    cfg = _smtp_settings()
    if not cfg["host"]:
        return False, "SMTP_HOST is not configured."

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((str(cfg["from_name"]), str(cfg["from_email"])))
    msg["To"] = recipient
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP(str(cfg["host"]), int(cfg["port"]), timeout=12) as smtp:
            if cfg["use_tls"]:
                smtp.starttls()
            if cfg["username"] and cfg["password"]:
                smtp.login(str(cfg["username"]), str(cfg["password"]))
            smtp.send_message(msg)
        return True, None
    except Exception as exc:
        return False, str(exc)


def send_verification_otp_email(recipient: str, name: str, otp_code: str, ttl_minutes: int = 5) -> tuple[bool, str | None]:
    safe_name = html.escape(name or "there")
    safe_otp = html.escape(otp_code)
    subject = "Verify your ProofForge email address"
    text = (
        f"Hi {name or 'there'},\n\n"
        f"Your ProofForge verification code is: {otp_code}\n\n"
        f"This code expires in {ttl_minutes} minutes.\n"
        "If you did not create a ProofForge account, you can safely ignore this email.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:700;color:#F5F7FA;">Verify your email address</h1>
      <p style="margin:0 0 18px;font-size:14px;line-height:1.6;color:#9AA4B2;">
        Hi {safe_name}, enter the 6-digit verification code below to activate your ProofForge account.
      </p>
      <div style="margin:20px 0;padding:18px;background:#0D0F12;border:1px solid #282E36;border-radius:12px;text-align:center;">
        <span style="font-family:ui-monospace,Menlo,Consolas,monospace;font-size:32px;font-weight:700;letter-spacing:0.24em;color:#10A37F;">{safe_otp}</span>
      </div>
      <p style="margin:0;font-size:13px;line-height:1.6;color:#9AA4B2;">
        This code expires in <strong style="color:#F5F7FA;">{ttl_minutes} minutes</strong>. If you didn't request this, ignore this email.
      </p>
    """
    return send_email(recipient, subject, text, _wrap_html(subject, body_html))


def send_welcome_email(recipient: str, name: str) -> tuple[bool, str | None]:
    safe_name = html.escape(name or "there")
    subject = "Welcome to ProofForge"
    text = (
        f"Hi {name or 'there'},\n\n"
        "Your ProofForge account is now active. You can sign in to run repository analyses, "
        "generate Harbor tasks, and verify the SHA-256 evidence ledger.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:700;color:#F5F7FA;">Welcome to ProofForge</h1>
      <p style="margin:0 0 14px;font-size:14px;line-height:1.6;color:#9AA4B2;">
        Hi {safe_name}, your email is verified and your ProofForge workspace is ready.
      </p>
      <p style="margin:0;font-size:13.5px;line-height:1.6;color:#9AA4B2;">
        You can now launch repository analyses, inspect AST gap evidence, run mutation gauntlets, and verify Harbor NOP/Oracle runs.
      </p>
    """
    return send_email(recipient, subject, text, _wrap_html(subject, body_html))


def send_password_reset_email(
    recipient: str,
    reset_url: str,
    otp_code: str,
    ttl_minutes: int = 15,
) -> tuple[bool, str | None]:
    safe_url = html.escape(reset_url)
    safe_otp = html.escape(otp_code)
    subject = "Reset your ProofForge password"
    text = (
        "A password reset was requested for your ProofForge account.\n\n"
        f"Reset code (expires in 5 minutes): {otp_code}\n"
        f"Or use this single-use reset link (expires in {ttl_minutes} minutes):\n{reset_url}\n\n"
        "If you did not request a password reset, you can safely ignore this email.\n"
    )
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:700;color:#F5F7FA;">Reset your password</h1>
      <p style="margin:0 0 16px;font-size:14px;line-height:1.6;color:#9AA4B2;">
        Enter this 6-digit verification code on the password reset page, or click the button below:
      </p>
      <div style="margin:18px 0;padding:16px;background:#0D0F12;border:1px solid #282E36;border-radius:12px;text-align:center;">
        <span style="font-family:ui-monospace,Menlo,Consolas,monospace;font-size:28px;font-weight:700;letter-spacing:0.22em;color:#10A37F;">{safe_otp}</span>
      </div>
      <div style="margin:20px 0;text-align:center;">
        <a href="{safe_url}" style="display:inline-block;padding:12px 22px;background:#10A37F;color:#FFFFFF;text-decoration:none;font-weight:600;font-size:14px;border-radius:8px;">
          Reset Password
        </a>
      </div>
      <p style="margin:0;font-size:12.5px;line-height:1.6;color:#9AA4B2;">
        The code expires in 5 minutes and the reset link expires in {ttl_minutes} minutes. If you didn't request this, ignore this email.
      </p>
    """
    return send_email(recipient, subject, text, _wrap_html(subject, body_html))


def send_password_changed_email(recipient: str) -> tuple[bool, str | None]:
    subject = "Your ProofForge password was changed"
    text = (
        "Your ProofForge account password was recently changed and active sessions were signed out.\n\n"
        "If you did not make this change, contact your administrator immediately.\n"
    )
    body_html = """
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:700;color:#F5F7FA;">Password updated</h1>
      <p style="margin:0 0 12px;font-size:14px;line-height:1.6;color:#9AA4B2;">
        Your ProofForge account password was changed and all previous sessions were invalidated.
      </p>
      <p style="margin:0;font-size:13px;line-height:1.6;color:#9AA4B2;">
        If you did not perform this action, please reset your password immediately or contact your administrator.
      </p>
    """
    return send_email(recipient, subject, text, _wrap_html(subject, body_html))


def send_security_alert_email(recipient: str, event_description: str) -> tuple[bool, str | None]:
    safe_event = html.escape(event_description)
    subject = "ProofForge Security Notification"
    text = f"Security notification for your ProofForge account:\n\n{event_description}\n"
    body_html = f"""
      <h1 style="margin:0 0 12px;font-size:20px;font-weight:700;color:#F5F7FA;">New account activity</h1>
      <p style="margin:0;font-size:14px;line-height:1.6;color:#9AA4B2;">{safe_event}</p>
    """
    return send_email(recipient, subject, text, _wrap_html(subject, body_html))
