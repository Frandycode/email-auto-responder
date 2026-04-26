"""
gmail_api/responder.py
───────────────────────
📧 Smart Auto Email Responder — Gmail API Version

Architecture:
  • OAuth2 authentication (credentials.json + token.json)
  • Gmail push notifications via Cloud Pub/Sub webhook
  • Flask micro-server receives webhook POSTs
  • Full smart-filter pipeline on every new message
  • AI or static reply via AIEngine
  • Hybrid storage (local JSON + Gmail label)

Quick start:
  1. Copy .env.example → .env and fill in values
  2. Place credentials.json from Google Cloud Console in gmail_api/
  3. Run: python gmail_api/responder.py --setup     (first-time OAuth)
  4. Run: python gmail_api/responder.py --serve     (start webhook server)
  5. Configure Pub/Sub push subscription to hit /webhook

Docs: https://developers.google.com/gmail/api/guides/push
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
import base64
import email
import json
import logging
import os
import re
import sys
import threading
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

# ── stdlib path fix so shared/ is importable when running directly ─────────────
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flask import Flask, jsonify, request

import certifi
import httplib2
import google_auth_httplib2

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from shared.config import (
    CREDS_FILE, TOKEN_FILE, GMAIL_ADDRESS, get_config
)
from shared.filter_engine import SmartFilterEngine
from shared.ai_engine import AIEngine
from shared.storage import HybridStorage

# ─── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("gmail_api.responder")

# ─── Gmail OAuth scopes ────────────────────────────────────────────────────────
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.labels",
    "https://www.googleapis.com/auth/gmail.modify",
]

app = Flask(__name__)

# ── Concurrency guards ────────────────────────────────────────────────────────
# httplib2 is NOT thread-safe. Flask dev server handles requests in multiple
# threads; Pub/Sub often delivers the same historyId 2-3 times simultaneously.
# A lock serialises all Gmail API calls; the seen-set deduplicates historyIds.
_gmail_lock:    threading.Lock = threading.Lock()
_seen_history:  set[str]       = set()
_MAX_SEEN       = 500   # cap memory usage — drop oldest entries when exceeded


# ═══════════════════════════════════════════════════════════════════════════════
# Gmail API helpers
# ═══════════════════════════════════════════════════════════════════════════════

def get_gmail_service():
    """
    Returns an authenticated Gmail API service object.
    Handles token refresh automatically; opens browser for first-time auth.
    """
    # BaseCredentials is the shared parent of oauth2.Credentials AND
    # external_account_authorized_user.Credentials — satisfies Pylance for
    # the union type that run_local_server() may return.
    from google.auth.credentials import Credentials as BaseCredentials

    creds: BaseCredentials | None = None

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:  # type: ignore[union-attr]
            creds.refresh(Request())
        else:
            if not CREDS_FILE.exists():
                logger.error(
                    "credentials.json not found at %s\n"
                    "Download it from Google Cloud Console → APIs & Services → Credentials",
                    CREDS_FILE,
                )
                sys.exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(CREDS_FILE, SCOPES)

            # ── WSL2-safe manual auth flow ────────────────────────────────────
            # run_local_server() fails in WSL2 because the Windows browser
            # cannot reach the WSL2 network interface on localhost.
            #
            # This flow works without any local server:
            #   1. Print the auth URL  →  user opens in Windows browser
            #   2. User approves       →  browser redirects to localhost:PORT
            #   3. Browser shows ERR_CONNECTION_REFUSED (expected in WSL2)
            #   4. User copies the full URL from the address bar
            #   5. Pastes it here     →  we extract the code and fetch token
            #
            # InstalledAppFlow sets redirect_uri=http://localhost automatically
            # for Desktop app credentials, so fetch_token works correctly.
            # Allow http://localhost for OAuth redirect (local dev only).
            # oauthlib enforces HTTPS by default — this env var disables that
            # check specifically for loopback addresses.
            os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

            # Desktop app redirect_uri must be set explicitly when bypassing
            # run_local_server() — Google requires it in the auth URL.
            flow.redirect_uri = "http://localhost"

            auth_url, _ = flow.authorization_url(
                access_type="offline",
                prompt="consent",
            )
            print()
            print("─" * 68)
            print("  STEP 1 — Open this URL in your Windows browser:")
            print()
            print(f"  {auth_url}")
            print()
            print("─" * 68)
            print("  STEP 2 — Sign in and click Allow.")
            print()
            print("  STEP 3 — Your browser will show ERR_CONNECTION_REFUSED.")
            print("           That is expected. Copy the FULL URL from the")
            print("           browser address bar (starts with http://localhost)")
            print()
            redirect_url = input("  STEP 4 — Paste the full URL here and press Enter: ").strip()
            print()

            flow.fetch_token(authorization_response=redirect_url)
            oauth_creds: Credentials = flow.credentials  # type: ignore[assignment]
            creds = oauth_creds

        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        # .to_json() lives on oauth2.Credentials — safe here because we only
        # reach this branch after a fresh OAuth flow or a file-loaded token.
        TOKEN_FILE.write_text(creds.to_json())  # type: ignore[union-attr]
        logger.info("Token saved to %s", TOKEN_FILE)

    # Use certifi CA bundle to fix SSL errors with httplib2 in WSL2
    http = httplib2.Http(ca_certs=certifi.where())
    authed_http = google_auth_httplib2.AuthorizedHttp(creds, http=http)
    return build("gmail", "v1", http=authed_http)


def fetch_full_message(service, msg_id: str) -> dict:
    """Fetch complete message payload from Gmail API."""
    return service.users().messages().get(
        userId="me",
        id=msg_id,
        format="full",
    ).execute()


def get_header(msg: dict, name: str) -> str:
    """Extract a specific header value from a Gmail message dict."""
    headers = msg.get("payload", {}).get("headers", [])
    for h in headers:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def decode_body(msg: dict) -> str:
    """
    Extract plain-text body from a Gmail message.
    Handles simple and multipart messages.
    """
    payload = msg.get("payload", {})

    def _decode_part(part: dict) -> str:
        data = part.get("body", {}).get("data", "")
        if data:
            return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
        return ""

    mime_type = payload.get("mimeType", "")

    # Simple non-multipart message
    if "multipart" not in mime_type:
        return _decode_part(payload)

    # Multipart: prefer text/plain
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/plain":
            return _decode_part(part)

    # Fallback: first part
    parts = payload.get("parts", [])
    return _decode_part(parts[0]) if parts else ""


def extract_sender_name(from_header: str) -> str:
    """'John Doe <john@example.com>' → 'John'"""
    match = re.match(r"^\"?([^\"<]+)\"?\s*<", from_header)
    if match:
        return match.group(1).strip().split()[0]
    return "there"


def send_reply(
    service,
    to:         str,
    subject:    str,
    plain_text: str,
    html_body:  str,
    thread_id:  str,
) -> None:
    """Compose and send a reply within the original Gmail thread."""
    msg = MIMEMultipart("alternative")
    msg["To"]      = to
    msg["From"]    = GMAIL_ADDRESS
    msg["Subject"] = f"Re: {subject}" if not subject.startswith("Re:") else subject

    msg.attach(MIMEText(plain_text, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()

    service.users().messages().send(
        userId="me",
        body={"raw": raw, "threadId": thread_id},
    ).execute()

    logger.info("✅  Reply sent to %s | subject: %s", to, subject)


# ═══════════════════════════════════════════════════════════════════════════════
# Core responder logic
# ═══════════════════════════════════════════════════════════════════════════════

def process_message(
    service,
    storage:   HybridStorage,
    gmail_msg_id: str,
    dry_run:   bool = False,
) -> None:
    """
    Full pipeline for a single Gmail message ID:
      parse → filter → reply → store → label

    dry_run=True runs the full pipeline (fetch, filter, AI generate)
    but skips sending the email and writing to storage/label.
    """
    cfg    = get_config()
    engine = SmartFilterEngine(cfg, storage)
    ai     = AIEngine(enabled=cfg.get("AI_ENABLED", True))

    try:
        msg = fetch_full_message(service, gmail_msg_id)
    except HttpError as exc:
        logger.error("Failed to fetch message %s: %s", gmail_msg_id, exc)
        return

    # ── Parse headers ─────────────────────────────────────────────────────────
    sender     = get_header(msg, "From")
    subject    = get_header(msg, "Subject")
    to_field   = get_header(msg, "To")
    cc_field   = get_header(msg, "Cc")
    message_id = get_header(msg, "Message-ID")
    thread_id  = msg.get("threadId", "")
    body_text  = decode_body(msg)

    logger.info("📩  Processing | From: %s | Subject: %s", sender, subject)

    email_data = {
        "sender":     sender,
        "subject":    subject,
        "body_text":  body_text,
        "to_field":   to_field,
        "cc_field":   cc_field,
        "message_id": message_id,
    }

    # ── Smart filter ──────────────────────────────────────────────────────────
    result = engine.evaluate(email_data)
    logger.info(
        "🔍  Filter verdict: %s | reason: %s",
        "ACCEPT" if result.accepted else "REJECT",
        result.reason,
    )

    if not result:
        return   # silently skip — no reply sent

    # ── Generate reply ────────────────────────────────────────────────────────
    sender_name = extract_sender_name(sender)
    plain_text, html_body = ai.generate(
        sender_name  = sender_name,
        subject      = subject,
        body_snippet = body_text[:400],
        category     = result.category,
    )

    # ── Dry run — print preview and stop ─────────────────────────────────────
    if dry_run:
        print()
        print("─" * 68)
        print("  🧪  DRY RUN — no email sent, nothing stored")
        print("─" * 68)
        print(f"  To      : {sender}")
        print(f"  Subject : Re: {subject}")
        print(f"  Category: {result.category}  |  Score: {result.score}")
        print(f"  AI used : {ai.enabled}")
        print()
        print("  ── Reply preview (plain text) ──────────────────────────────")
        for line in plain_text.splitlines():
            print(f"  {line}")
        print("─" * 68)
        print()
        return

    # ── Send reply ────────────────────────────────────────────────────────────
    try:
        send_reply(service, sender, subject, plain_text, html_body, thread_id)
    except HttpError as exc:
        logger.error("Failed to send reply to %s: %s", sender, exc)
        return

    # ── Store + label ─────────────────────────────────────────────────────────
    storage.record_and_label(
        sender       = sender,
        message_id   = message_id,
        subject      = subject,
        category     = result.category,
        ai_used      = ai.enabled,
        score        = result.score,
        gmail_msg_id = gmail_msg_id,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Flask webhook endpoint  (Gmail Pub/Sub push)
# ═══════════════════════════════════════════════════════════════════════════════

_service = None
_storage: HybridStorage | None = None


@app.route("/webhook", methods=["POST"])
def gmail_webhook():
    """
    Gmail Cloud Pub/Sub push endpoint.
    Google sends a base64-encoded JSON notification like:
      { "message": { "data": "<base64>", "messageId": "..." }, "subscription": "..." }
    The decoded data contains:
      { "emailAddress": "you@gmail.com", "historyId": "12345" }
    """
    envelope = request.get_json(silent=True)
    if not envelope or "message" not in envelope:
        logger.warning("Invalid Pub/Sub envelope received")
        return jsonify({"error": "bad request"}), 400

    try:
        raw_data = base64.urlsafe_b64decode(
            envelope["message"]["data"] + "=="
        ).decode()
        notification = json.loads(raw_data)
    except Exception as exc:
        logger.error("Failed to decode Pub/Sub message: %s", exc)
        return jsonify({"error": "decode failed"}), 400

    history_id = notification.get("historyId")
    logger.info("📬  Webhook received | historyId=%s", history_id)

    if not history_id or not _service:
        return jsonify({"status": "ignored"}), 200

    # ── Deduplicate + serialise ────────────────────────────────────────────────
    # Pub/Sub retries unacknowledged messages, often delivering the same
    # historyId 2-3x simultaneously. The lock prevents concurrent httplib2
    # calls (not thread-safe); the seen-set drops duplicate historyIds fast.
    with _gmail_lock:
        if history_id in _seen_history:
            logger.info("⏭   Skipping duplicate historyId=%s", history_id)
            return jsonify({"status": "duplicate"}), 200

        # Evict all entries when cap exceeded to keep memory bounded
        if len(_seen_history) >= _MAX_SEEN:
            _seen_history.clear()
        _seen_history.add(history_id)

        # ── Fetch new messages via Gmail History API ───────────────────────────
        try:
            history = _service.users().history().list(
                userId="me",
                startHistoryId=history_id,
                historyTypes=["messageAdded"],
            ).execute()
        except HttpError as exc:
            logger.error("History fetch failed: %s", exc)
            return jsonify({"error": "history fetch failed"}), 500

        # Guard: _storage must be initialised before processing messages.
        if _storage is None:
            logger.error("Webhook fired before _storage was initialised — ignoring")
            return jsonify({"error": "server not ready"}), 503

        records = history.get("history", [])
        for record in records:
            for added in record.get("messagesAdded", []):
                gmail_msg_id = added["message"]["id"]
                process_message(_service, _storage, gmail_msg_id)

    return jsonify({"status": "ok"}), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "healthy", "service": "gmail-auto-responder"}), 200


# ═══════════════════════════════════════════════════════════════════════════════
# CLI entry points
# ═══════════════════════════════════════════════════════════════════════════════

def cmd_setup():
    """Trigger OAuth2 flow and save token."""
    logger.info("Starting OAuth2 setup flow …")
    service = get_gmail_service()
    profile = service.users().getProfile(userId="me").execute()
    logger.info("✅  Authenticated as: %s", profile.get("emailAddress"))


def cmd_test(msg_id: str, dry_run: bool = False):
    """Process a single message by ID (useful for local testing)."""
    service = get_gmail_service()
    cfg     = get_config()
    storage = HybridStorage(
        label_name    = cfg.get("GMAIL_LABEL", "Auto-Replied"),
        gmail_service = service,
    )
    process_message(service, storage, msg_id, dry_run=dry_run)


def cmd_serve(port: int = 8080):
    """Start the Flask webhook server."""
    global _service, _storage

    logger.info("🚀  Starting Gmail webhook server on port %d …", port)
    _service = get_gmail_service()
    cfg      = get_config()
    _storage = HybridStorage(
        label_name    = cfg.get("GMAIL_LABEL", "Auto-Replied"),
        gmail_service = _service,
    )
    logger.info("✅  Gmail service ready. Listening for webhooks …")
    app.run(host="0.0.0.0", port=port, debug=False, threaded=False)


# ─── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Smart Auto Email Responder — Gmail API Version",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Commands:
  --setup                    Run OAuth2 flow and save token
  --serve                    Start webhook server (default port 8080)
  --test <msg_id>            Process a single Gmail message ID
  --test <msg_id> --dry-run  Preview reply without sending or storing
  --port <n>                 Webhook port (default: 8080)

Examples:
  python gmail_api/responder.py --setup
  python gmail_api/responder.py --serve --port 8080
  python gmail_api/responder.py --test 18a3f9c2d4e5b6a7
  python gmail_api/responder.py --test 18a3f9c2d4e5b6a7 --dry-run
        """,
    )
    parser.add_argument("--setup",    action="store_true", help="Run OAuth2 flow")
    parser.add_argument("--serve",    action="store_true", help="Start webhook server")
    parser.add_argument("--test",     metavar="MSG_ID",    help="Test with a single Gmail message ID")
    parser.add_argument("--dry-run",  action="store_true", help="Preview reply without sending or storing")
    parser.add_argument("--port",     type=int, default=8080)
    args = parser.parse_args()

    if args.setup:
        cmd_setup()
    elif args.test:
        cmd_test(args.test, dry_run=args.dry_run)
    elif args.serve:
        cmd_serve(args.port)
    else:
        parser.print_help()
