"""
imap_smtp/responder.py
───────────────────────
📧 Smart Auto Email Responder — IMAP / SMTP Scheduler Version

Architecture:
  • IMAP (SSL) to read UNSEEN emails from Gmail
  • SMTP (TLS) to send replies
  • schedule library for polling loop (every N minutes)
  • Full smart-filter pipeline on every unread message
  • AI or static reply via AIEngine
  • Hybrid storage (local JSON + IMAP keyword label)

Quick start:
  1. Copy .env.example → .env and fill values
  2. Enable Gmail App Password (Google Account → Security → App passwords)
  3. Enable IMAP in Gmail Settings → See all settings → Forwarding and POP/IMAP
  4. Run: python imap_smtp/responder.py

For cron (Linux/macOS):
  */5 * * * * /usr/bin/python3 /full/path/to/imap_smtp/responder.py --once

For Windows Task Scheduler:
  Trigger: every 5 min
  Action:  python C:\\path\\to\\imap_smtp\\responder.py --once
"""
# ─────────────────────────────────────────────────────────────────────────────
# Author   : Frandy Slueue
# Title    : Software Engineering · Security · IT Operations
# Portfolio: https://frandycode.dev
# GitHub   : https://github.com/frandycode
# Email    : frandyslueue@gmail.com
# Location : Tulsa, OK & Dallas, TX (Central Time)
# Project  : Smart Auto Email Responder
# ─────────────────────────────────────────────────────────────────────────────


from __future__ import annotations

import argparse
import email as email_lib
import email.header
import imaplib
import logging
import signal
import smtplib
import ssl
import sys
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional

import schedule

# ── stdlib path fix so shared/ is importable when running directly ─────────────
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.config import GMAIL_ADDRESS, APP_PASSWORD, get_config
from shared.filter_engine import SmartFilterEngine
from shared.ai_engine import AIEngine
from shared.storage import HybridStorage

# ─── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("imap_smtp.responder")

# ─── IMAP / SMTP constants ─────────────────────────────────────────────────────
IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587     # STARTTLS


# ═══════════════════════════════════════════════════════════════════════════════
# IMAP helpers
# ═══════════════════════════════════════════════════════════════════════════════

def open_imap() -> imaplib.IMAP4_SSL:
    """Open an authenticated IMAP connection."""
    if not GMAIL_ADDRESS or not APP_PASSWORD:
        logger.error(
            "GMAIL_ADDRESS or APP_PASSWORD not set in environment. "
            "Copy .env.example → .env and fill in values."
        )
        sys.exit(1)

    conn = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    conn.login(GMAIL_ADDRESS, APP_PASSWORD)
    conn.select("INBOX")
    logger.info("✅  IMAP connected as %s", GMAIL_ADDRESS)
    return conn


def fetch_unseen_ids(conn: imaplib.IMAP4_SSL) -> list[bytes]:
    """Return list of UNSEEN message UIDs."""
    status, data = conn.search(None, "UNSEEN")
    if status != "OK" or not data[0]:
        return []
    return data[0].split()


def fetch_headers(conn: imaplib.IMAP4_SSL, uid: bytes) -> Optional[email_lib.message.Message]:
    """
    Stage 1 — fetch headers ONLY (From, Subject, To, CC, Message-ID).
    Uses BODY.PEEK so the \Seen flag is NOT set — we control that ourselves.
    This is a tiny fraction of the full message size, making bulk rejection
    extremely fast without downloading attachments or body content.
    """
    status, data = conn.fetch(uid, "(BODY.PEEK[HEADER])")
    if status != "OK" or not data or not data[0]:
        return None
    raw = data[0][1]
    return email_lib.message_from_bytes(raw)


def fetch_body(conn: imaplib.IMAP4_SSL, uid: bytes) -> str:
    """
    Stage 2 — fetch plain-text body ONLY, called after filter ACCEPTS.
    Downloads text/plain part only — skips HTML parts and attachments.
    Uses BODY.PEEK[1] which fetches the first body part without setting \Seen.
    Falls back to BODY.PEEK[TEXT] for simple non-multipart messages.
    """
    # Try multipart first part (plain text in most emails)
    for section in ["BODY.PEEK[1]", "BODY.PEEK[TEXT]"]:
        status, data = conn.fetch(uid, f"({section})")
        if status == "OK" and data and data[0] and isinstance(data[0], tuple):
            raw = data[0][1]
            if raw:
                try:
                    return raw.decode("utf-8", errors="replace")
                except Exception:
                    return ""
    return ""


def decode_header_value(raw: str) -> str:
    """Decode RFC 2047-encoded header values (e.g. =?utf-8?...)."""
    parts = email.header.decode_header(raw or "")
    decoded = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            decoded.append(chunk)
    return " ".join(decoded)


def extract_body(msg: email_lib.message.Message) -> str:
    """Extract plain-text body from a parsed email message."""
    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            cd = str(part.get("Content-Disposition", ""))
            if ct == "text/plain" and "attachment" not in cd:
                charset = part.get_content_charset() or "utf-8"
                return part.get_payload(decode=True).decode(charset, errors="replace")
    else:
        charset = msg.get_content_charset() or "utf-8"
        return msg.get_payload(decode=True).decode(charset, errors="replace")
    return ""


def extract_sender_name(from_header: str) -> str:
    """'John Doe <john@example.com>' → 'John'"""
    import re
    match = re.match(r"^\"?([^\"<]+)\"?\s*<", from_header)
    if match:
        return match.group(1).strip().split()[0]
    return "there"


def mark_seen(conn: imaplib.IMAP4_SSL, uid: bytes) -> None:
    """Mark a message as \\Seen so it won't be fetched again."""
    conn.store(uid, "+FLAGS", "\\Seen")


# ═══════════════════════════════════════════════════════════════════════════════
# SMTP helpers
# ═══════════════════════════════════════════════════════════════════════════════

def send_reply(
    to:         str,
    subject:    str,
    plain_text: str,
    html_body:  str,
    reply_to_id: str = "",
) -> None:
    """
    Send a reply via SMTP with STARTTLS.
    Sets In-Reply-To and References headers for proper Gmail threading.
    """
    msg = MIMEMultipart("alternative")
    msg["To"]      = to
    msg["From"]    = GMAIL_ADDRESS
    msg["Subject"] = f"Re: {subject}" if not subject.lower().startswith("re:") else subject

    if reply_to_id:
        msg["In-Reply-To"] = reply_to_id
        msg["References"]  = reply_to_id

    msg.attach(MIMEText(plain_text, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    context = ssl.create_default_context()
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.ehlo()
        server.starttls(context=context)
        server.login(GMAIL_ADDRESS, APP_PASSWORD)
        server.sendmail(GMAIL_ADDRESS, to, msg.as_string())

    logger.info("✅  Reply sent to %s | subject: %s", to, subject)


# ═══════════════════════════════════════════════════════════════════════════════
# Core check-and-reply logic
# ═══════════════════════════════════════════════════════════════════════════════

def check_and_reply() -> None:
    """
    Main job executed by the scheduler.
      1. Connect IMAP
      2. Search INBOX for UNSEEN message UIDs only (no content downloaded)
      3. Close listing connection — reopen per-message to avoid idle timeout
      4. Per message:
           a. Fetch headers only  → run filter (most emails rejected here)
           b. If accepted, fetch body → re-run filter with full context
           c. Generate AI reply → send → store → label
      5. Mark each message \Seen regardless of outcome
    """
    cfg = get_config()
    logger.info("🔄  Starting email check …")

    try:
        conn = open_imap()
    except imaplib.IMAP4.error as exc:
        logger.error("IMAP connection failed: %s", exc)
        return

    storage = HybridStorage(
        label_name = cfg.get("GMAIL_LABEL", "Auto-Replied"),
        imap_conn  = conn,
    )
    engine = SmartFilterEngine(cfg, storage)
    ai     = AIEngine(enabled=cfg.get("AI_ENABLED", True))

    unseen = fetch_unseen_ids(conn)
    logger.info("📬  Found %d unseen message(s)", len(unseen))

    # Close the listing connection — we reopen per-message to avoid
    # Gmail's ~60s idle IMAP timeout dropping the socket mid-processing.
    try:
        conn.logout()
    except Exception:
        pass

    for uid_bytes in unseen:
        # Reconnect for each message — keeps connection fresh
        try:
            conn = open_imap()
        except imaplib.IMAP4.error as exc:
            logger.error("IMAP reconnect failed: %s", exc)
            break

        try:
            _process_uid(conn, storage, engine, ai, uid_bytes)
        except Exception as exc:
            logger.error("Unexpected error processing UID %s: %s", uid_bytes, exc, exc_info=True)
        finally:
            # Always mark seen so we never re-process
            try:
                mark_seen(conn, uid_bytes)
            except Exception:
                pass
            try:
                conn.logout()
            except Exception:
                pass

    logger.info("✅  Email check complete.")


def _process_uid(
    conn:    imaplib.IMAP4_SSL,
    storage: HybridStorage,
    engine:  SmartFilterEngine,
    ai:      AIEngine,
    uid:     bytes,
) -> None:
    """
    Two-stage fetch pipeline for a single IMAP message UID.

    Stage 1 — headers only (tiny, fast):
        Fetch From / Subject / To / CC / Message-ID without downloading
        the body or any attachments. Run the full filter on headers alone.
        Most emails are rejected here (no-reply, bulk signals, wrong domain)
        without ever touching the message body — saves significant bandwidth
        and time on large mailboxes.

    Stage 2 — body fetch (only on ACCEPT):
        Download just the plain-text body part for the AI prompt snippet.
        Skips HTML parts and attachments entirely.
    """
    # ── Stage 1: headers only ─────────────────────────────────────────────────
    headers_msg = fetch_headers(conn, uid)
    if not headers_msg:
        logger.warning("Could not fetch headers for UID=%s", uid)
        return

    sender     = decode_header_value(headers_msg.get("From", ""))
    subject    = decode_header_value(headers_msg.get("Subject", "(no subject)"))
    to_field   = decode_header_value(headers_msg.get("To", ""))
    cc_field   = decode_header_value(headers_msg.get("Cc", ""))
    message_id = headers_msg.get("Message-ID", "")

    logger.info("📩  Processing | From: %s | Subject: %s", sender, subject)

    # Run filter with empty body — all header-level checks run fine without it.
    # Body is only needed for keyword matching, which we fetch below if needed.
    email_data = {
        "sender":     sender,
        "subject":    subject,
        "body_text":  "",          # empty at stage 1
        "to_field":   to_field,
        "cc_field":   cc_field,
        "message_id": message_id,
    }

    result = engine.evaluate(email_data)

    # If rejected on headers alone — done, no body download needed
    if not result:
        logger.info("🔍  Filter verdict: REJECT | reason: %s", result.reason)
        return

    # ── Stage 2: body fetch (ACCEPT path only) ────────────────────────────────
    # Re-run filter with body so keyword matching has full context.
    body_text  = fetch_body(conn, uid)
    email_data["body_text"] = body_text
    result     = engine.evaluate(email_data)

    logger.info(
        "🔍  Filter verdict: %s | reason: %s",
        "ACCEPT" if result.accepted else "REJECT",
        result.reason,
    )

    if not result:
        return

    # ── Generate reply ────────────────────────────────────────────────────────
    sender_name           = extract_sender_name(sender)
    plain_text, html_body = ai.generate(
        sender_name  = sender_name,
        subject      = subject,
        body_snippet = body_text[:400],
        category     = result.category,
    )

    # ── Send reply ────────────────────────────────────────────────────────────
    try:
        send_reply(sender, subject, plain_text, html_body, message_id)
    except smtplib.SMTPException as exc:
        logger.error("SMTP send failed for %s: %s", sender, exc)
        return

    # ── Store + label ─────────────────────────────────────────────────────────
    storage.record_and_label(
        sender     = sender,
        message_id = message_id,
        subject    = subject,
        category   = result.category,
        ai_used    = ai.enabled,
        score      = result.score,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Scheduler loop
# ═══════════════════════════════════════════════════════════════════════════════

def run_scheduler(interval_min: int) -> None:
    """
    Schedules check_and_reply() every `interval_min` minutes.
    Handles SIGINT / SIGTERM for clean shutdown.
    """
    logger.info(
        "🕐  Scheduler started — checking every %d minute(s). "
        "Press Ctrl+C to stop.",
        interval_min,
    )

    # Run once immediately on startup
    check_and_reply()

    schedule.every(interval_min).minutes.do(check_and_reply)

    def _shutdown(sig, frame):
        logger.info("Shutdown signal received. Exiting …")
        sys.exit(0)

    signal.signal(signal.SIGINT,  _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    while True:
        schedule.run_pending()
        time.sleep(30)   # check schedule every 30 s to stay responsive


# ─── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Smart Auto Email Responder — IMAP/SMTP Scheduler Version",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Continuous scheduler (reads interval from runtime_config.json)
  python imap_smtp/responder.py

  # Run exactly once (useful for cron / Task Scheduler)
  python imap_smtp/responder.py --once

  # Override polling interval
  python imap_smtp/responder.py --interval 10

Cron (Linux/macOS) — run every 5 min:
  */5 * * * * /usr/bin/python3 /path/to/imap_smtp/responder.py --once

Windows Task Scheduler — every 5 min:
  Action: python C:\\path\\imap_smtp\\responder.py --once
        """,
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single check then exit (ideal for cron/Task Scheduler)",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help="Override polling interval in minutes (default: from runtime_config.json)",
    )
    args = parser.parse_args()

    if args.once:
        check_and_reply()
    else:
        cfg      = get_config()
        interval = args.interval or cfg.get("CHECK_INTERVAL_MIN", 5)
        run_scheduler(interval)