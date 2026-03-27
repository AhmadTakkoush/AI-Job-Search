"""
Email notifier — supports two backends, tried in order:

  1. Resend API  (set RESEND_API_KEY)          — recommended, no SMTP needed
  2. SMTP        (set SMTP_HOST/USER/PASS)      — Gmail, Brevo, SMTP2GO, etc.

Only NOTIFY_EMAIL is always required.
"""

from __future__ import annotations

import logging
import os
import smtplib
from dataclasses import dataclass, field
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)


@dataclass
class RunReport:
    """Collects data during a pipeline run for the email summary."""
    run_at: datetime = field(default_factory=datetime.utcnow)
    new_jobs_found: int = 0
    jobs_scored: int = 0
    jobs_skipped: int = 0
    applications_submitted: int = 0
    applications_failed: int = 0
    needs_review: int = 0
    top_matches: list[dict] = field(default_factory=list)   # list of job dicts
    applied_jobs: list[dict] = field(default_factory=list)  # list of job dicts
    errors: list[str] = field(default_factory=list)


def _build_html(report: RunReport) -> str:
    top_rows = ""
    for j in report.top_matches[:10]:
        score = f"{j.get('score', 0):.0f}" if j.get('score') else "—"
        top_rows += (
            f"<tr>"
            f"<td>{j.get('title', '')}</td>"
            f"<td>{j.get('company', '')}</td>"
            f"<td style='text-align:center'>{score}</td>"
            f"<td><a href='{j.get('url', '')}'>View</a></td>"
            f"</tr>"
        )

    applied_rows = ""
    for j in report.applied_jobs:
        applied_rows += (
            f"<tr>"
            f"<td>{j.get('title', '')}</td>"
            f"<td>{j.get('company', '')}</td>"
            f"<td>{j.get('ats_type', '—')}</td>"
            f"<td><a href='{j.get('url', '')}'>View</a></td>"
            f"</tr>"
        )

    error_rows = ""
    for e in report.errors:
        error_rows += f"<li style='color:#c00'>{e}</li>"

    run_time = report.run_at.strftime("%Y-%m-%d %H:%M UTC")

    return f"""
<!DOCTYPE html>
<html>
<head>
<style>
  body {{ font-family: Arial, sans-serif; font-size: 14px; color: #222; max-width: 700px; margin: 0 auto; padding: 20px; }}
  h1 {{ color: #2563eb; font-size: 20px; border-bottom: 2px solid #2563eb; padding-bottom: 8px; }}
  h2 {{ color: #374151; font-size: 15px; margin-top: 24px; }}
  .stats {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 16px 0; }}
  .stat {{ background: #f3f4f6; border-radius: 8px; padding: 12px; text-align: center; }}
  .stat-num {{ font-size: 28px; font-weight: bold; color: #2563eb; }}
  .stat-label {{ font-size: 11px; color: #6b7280; text-transform: uppercase; letter-spacing: 0.5px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
  th {{ background: #f3f4f6; text-align: left; padding: 8px; font-size: 12px; color: #6b7280; text-transform: uppercase; }}
  td {{ padding: 8px; border-bottom: 1px solid #e5e7eb; font-size: 13px; }}
  td a {{ color: #2563eb; text-decoration: none; }}
  .empty {{ color: #9ca3af; font-style: italic; font-size: 13px; padding: 8px; }}
  .footer {{ margin-top: 32px; font-size: 11px; color: #9ca3af; border-top: 1px solid #e5e7eb; padding-top: 12px; }}
</style>
</head>
<body>

<h1>Job Agent Daily Report</h1>
<p style="color:#6b7280; font-size:13px;">Run at {run_time}</p>

<div class="stats">
  <div class="stat">
    <div class="stat-num">{report.new_jobs_found}</div>
    <div class="stat-label">New Jobs Found</div>
  </div>
  <div class="stat">
    <div class="stat-num">{report.jobs_scored}</div>
    <div class="stat-label">Scored Above Threshold</div>
  </div>
  <div class="stat">
    <div class="stat-num">{report.applications_submitted}</div>
    <div class="stat-label">Applications Sent</div>
  </div>
</div>

<h2>Applications Submitted</h2>
{"<table><thead><tr><th>Title</th><th>Company</th><th>ATS</th><th>Link</th></tr></thead><tbody>" + applied_rows + "</tbody></table>" if applied_rows else '<p class="empty">No applications submitted this run.</p>'}

<h2>Top New Matches</h2>
{"<table><thead><tr><th>Title</th><th>Company</th><th>Score</th><th>Link</th></tr></thead><tbody>" + top_rows + "</tbody></table>" if top_rows else '<p class="empty">No new high-scoring matches.</p>'}

{"<h2>Errors</h2><ul>" + error_rows + "</ul>" if report.errors else ""}

<div class="footer">
  Jobs skipped (below threshold): {report.jobs_skipped} &nbsp;|&nbsp;
  Applications needing review: {report.needs_review} &nbsp;|&nbsp;
  Failures: {report.applications_failed}
</div>

</body>
</html>
"""


def send_report(report: RunReport) -> bool:
    """Send the daily report email. Returns True if sent successfully."""
    notify_email = os.getenv("NOTIFY_EMAIL", "")
    if not notify_email:
        logger.warning("NOTIFY_EMAIL not set — skipping notification")
        return False

    subject = (
        f"Job Agent: {report.new_jobs_found} new jobs, "
        f"{report.applications_submitted} applications -- "
        f"{report.run_at.strftime('%b %d')}"
    )
    html = _build_html(report)
    return _send(to=notify_email, subject=subject, html=html)


def send_error_alert(subject: str, body: str) -> bool:
    """Send a one-off error alert email."""
    notify_email = os.getenv("NOTIFY_EMAIL", "")
    if not notify_email:
        return False
    return _send(
        to=notify_email,
        subject=f"[Job Agent ERROR] {subject}",
        html=f"<pre>{body}</pre>",
    )


def _send(to: str, subject: str, html: str) -> bool:
    """Try Resend first, then SMTP. Returns True if either succeeds."""
    # --- Backend 1: Resend API ---
    resend_key = os.getenv("RESEND_API_KEY", "")
    if resend_key:
        try:
            import resend
            resend.api_key = resend_key
            from_addr = os.getenv("RESEND_FROM", "Job Agent <onboarding@resend.dev>")
            resend.Emails.send({"from": from_addr, "to": to, "subject": subject, "html": html})
            logger.info("Email sent via Resend to %s", to)
            return True
        except Exception as e:
            logger.warning("Resend failed (%s), trying SMTP fallback...", e)

    # --- Backend 2: SMTP ---
    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")

    if not all([smtp_host, smtp_user, smtp_pass]):
        logger.warning(
            "No email backend configured. Set RESEND_API_KEY (easiest) "
            "or SMTP_HOST/SMTP_USER/SMTP_PASS in .env"
        )
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = to
    msg.attach(MIMEText(html, "html"))

    try:
        _smtp_send(smtp_host, smtp_port, smtp_user, smtp_pass, to, msg)
        logger.info("Email sent via SMTP to %s", to)
        return True
    except Exception as e:
        logger.error("SMTP send failed: %s", e)
        _log_smtp_hint(e)
        return False


def _smtp_send(
    host: str, port: int, user: str, password: str,
    recipient: str, msg: MIMEMultipart
) -> None:
    """Send via STARTTLS (port 587) or SSL (port 465)."""
    if port == 465:
        import ssl
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(host, port, context=ctx) as server:
            server.login(user, password)
            server.sendmail(user, recipient, msg.as_string())
    else:
        with smtplib.SMTP(host, port) as server:
            server.ehlo()
            server.starttls()
            server.login(user, password)
            server.sendmail(user, recipient, msg.as_string())


def _log_smtp_hint(error: Exception) -> None:
    msg = str(error)
    if "535" in msg or "authentication" in msg.lower():
        logger.error(
            "SMTP auth failed. Fix options:\n"
            "  Option A — Gmail (recommended):\n"
            "    1. Enable 2FA on your Google account\n"
            "    2. Go to myaccount.google.com/apppasswords\n"
            "    3. Create an app password for 'Mail'\n"
            "    4. In .env set:\n"
            "         SMTP_HOST=smtp.gmail.com\n"
            "         SMTP_PORT=587\n"
            "         SMTP_USER=your@gmail.com\n"
            "         SMTP_PASS=<16-char app password, no spaces>\n"
            "  Option B — Outlook with modern auth:\n"
            "    Basic auth is disabled by Microsoft since 2022.\n"
            "    Use a Gmail account instead."
        )
