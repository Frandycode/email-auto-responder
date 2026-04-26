"""
shared/storage.py
──────────────────
Hybrid storage layer.

  • Local  → auto_reply_log.json   (fast O(1) lookup, no network)
  • Remote → Gmail label "Auto-Replied" (visible in Gmail UI)

The Gmail-label write happens asynchronously in a background thread
so it never blocks the main reply flow.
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

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from shared.config import LOG_FILE

logger = logging.getLogger(__name__)


# ─── Local JSON storage ───────────────────────────────────────────────────────

class LocalStorage:
    """
    Thread-safe JSON file storage.

    Schema:
    {
        "<sender_addr>|<message_id>": {
            "sender":     "Name <addr>",
            "subject":    "...",
            "replied_at": "2025-01-01T09:00:00+00:00",
            "category":   "recruiter",
            "ai_used":    true,
            "score":      75
        },
        ...
    }
    """

    def __init__(self, log_file: Path = LOG_FILE):
        self.log_file = log_file
        self._lock    = threading.Lock()
        self._data: dict = self._load()

    # ── Public interface ──────────────────────────────────────────────────────

    def already_replied(self, sender: str, message_id: str) -> bool:
        key = self._key(sender, message_id)
        return key in self._data

    def record_reply(
        self,
        sender:     str,
        message_id: str,
        subject:    str,
        category:   str = "other",
        ai_used:    bool = False,
        score:      int  = 0,
    ) -> None:
        key = self._key(sender, message_id)
        entry = {
            "sender":     sender,
            "subject":    subject,
            "replied_at": datetime.now(timezone.utc).isoformat(),
            "category":   category,
            "ai_used":    ai_used,
            "score":      score,
        }
        with self._lock:
            self._data[key] = entry
            self._save()
        logger.debug("Stored reply log entry for key=%s", key)

    def get_all(self) -> dict:
        with self._lock:
            return dict(self._data)

    # ── Internal ──────────────────────────────────────────────────────────────

    @staticmethod
    def _key(sender: str, message_id: str) -> str:
        # Normalise both parts to avoid case / whitespace mismatches
        s = sender.lower().strip()
        m = (message_id or "").strip()
        return f"{s}|{m}"

    def _load(self) -> dict:
        if self.log_file.exists():
            try:
                with open(self.log_file) as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Could not load log file (%s) — starting fresh", exc)
        return {}

    def _save(self) -> None:
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.log_file.with_suffix(".tmp")
            with open(tmp, "w") as f:
                json.dump(self._data, f, indent=2)
            tmp.replace(self.log_file)   # atomic rename
        except OSError as exc:
            logger.error("Failed to write log file: %s", exc)


# ─── Gmail label storage ──────────────────────────────────────────────────────

class GmailLabelStorage:
    """
    Applies the 'Auto-Replied' label to a Gmail message.

    Accepts either:
      • A google-api-python-client service object (Gmail API version)
      • An imaplib.IMAP4_SSL connection  (IMAP/SMTP version)

    If neither is provided the label step is silently skipped — the
    local JSON log is the source of truth for duplicate detection.
    """

    def __init__(
        self,
        label_name: str = "Auto-Replied",
        gmail_service=None,   # google.oauth2 service (gmail api version)
        imap_conn=None,       # imaplib connection  (imap/smtp version)
    ):
        self.label_name    = label_name
        self.gmail_service = gmail_service
        self.imap_conn     = imap_conn

    def apply_label(self, message_id: str, gmail_msg_id: Optional[str] = None) -> None:
        """Fire-and-forget: run in a daemon thread so main flow isn't blocked."""
        t = threading.Thread(
            target=self._apply,
            args=(message_id, gmail_msg_id),
            daemon=True,
        )
        t.start()

    def _apply(self, message_id: str, gmail_msg_id: Optional[str]) -> None:
        try:
            if self.gmail_service and gmail_msg_id:
                self._apply_via_api(gmail_msg_id)
            elif self.imap_conn:
                self._apply_via_imap(message_id)
        except Exception as exc:
            logger.warning("Label application failed (non-fatal): %s", exc)

    def _apply_via_api(self, gmail_msg_id: str) -> None:
        """Gmail API: add label by label name (creates label if missing)."""
        svc       = self.gmail_service
        label_id  = self._get_or_create_label_id(svc)
        svc.users().messages().modify(
            userId="me",
            id=gmail_msg_id,
            body={"addLabelIds": [label_id]},
        ).execute()
        logger.info("Gmail API label '%s' applied to msg %s", self.label_name, gmail_msg_id)

    def _apply_via_imap(self, message_id: str) -> None:
        """IMAP: use STORE +FLAGS to apply a keyword flag as a label."""
        # Guard: conn is Optional — Pylance needs this explicit check
        if self.imap_conn is None:
            logger.warning("_apply_via_imap called but imap_conn is None — skipping")
            return

        conn = self.imap_conn   # narrowed to IMAP4_SSL, no longer Optional
        status, data = conn.search(None, f'HEADER Message-ID "{message_id}"')
        if status == "OK" and data[0]:
            uid = data[0].split()[-1]
            conn.store(uid, "+X-GM-LABELS", f'"{self.label_name}"')
            logger.info("IMAP label '%s' applied to msg %s", self.label_name, message_id)

    def _get_or_create_label_id(self, svc) -> str:
        """Return existing label ID or create it."""
        labels = svc.users().labels().list(userId="me").execute().get("labels", [])
        for lbl in labels:
            if lbl["name"].lower() == self.label_name.lower():
                return lbl["id"]
        # Create
        body = {
            "name":                  self.label_name,
            "labelListVisibility":   "labelShow",
            "messageListVisibility": "show",
        }
        new_label = svc.users().labels().create(userId="me", body=body).execute()
        logger.info("Created Gmail label '%s'", self.label_name)
        return new_label["id"]


# ─── Combined storage facade ──────────────────────────────────────────────────

class HybridStorage:
    """
    Unified interface used by both tools.
    Delegates duplicate detection to LocalStorage (fast, offline).
    Delegates label writing to GmailLabelStorage (async, network).
    """

    def __init__(
        self,
        label_name: str = "Auto-Replied",
        gmail_service=None,
        imap_conn=None,
    ):
        self.local = LocalStorage()
        self.label = GmailLabelStorage(
            label_name=label_name,
            gmail_service=gmail_service,
            imap_conn=imap_conn,
        )

    def already_replied(self, sender: str, message_id: str) -> bool:
        return self.local.already_replied(sender, message_id)

    def record_and_label(
        self,
        sender:      str,
        message_id:  str,
        subject:     str,
        category:    str  = "other",
        ai_used:     bool = False,
        score:       int  = 0,
        gmail_msg_id: Optional[str] = None,
    ) -> None:
        self.local.record_reply(sender, message_id, subject, category, ai_used, score)
        self.label.apply_label(message_id, gmail_msg_id)
