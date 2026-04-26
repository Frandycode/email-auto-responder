"""
shared/filter_engine.py
────────────────────────
Production-grade smart filtering engine.

Decision pipeline:
  1. Hard block checks   (self, no-reply, automated)
  2. Bulk email checks   (multi-recipient, unsubscribe signals)
  3. Business hours gate (skipped in vacation mode)
  4. Recruiter-mode filter
  5. LinkedIn intelligent filter
  6. Duplicate guard     (already replied?)

Returns FilterResult dataclass so callers know exactly WHY an email
was accepted or rejected — useful for logging and future analytics.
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

import re
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from shared.config import (
    GMAIL_ADDRESS,
    ALLOWED_SENDERS,
    ALLOWED_DOMAINS,
    BLOCKED_SENDER_PATTERNS,
    RECRUITER_KEYWORDS,
    LINKEDIN_PERSONALIZED,
    BULK_SIGNALS,
)

logger = logging.getLogger(__name__)


# ─── Result dataclass ─────────────────────────────────────────────────────────

@dataclass
class FilterResult:
    accepted:    bool
    reason:      str                        # human-readable verdict
    category:    str = "unknown"            # recruiter | personal | linkedin | other
    score:       int = 0                    # 0-100 priority score (future use)
    metadata:    dict = field(default_factory=dict)

    def __bool__(self):
        return self.accepted


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _normalise(text: str) -> str:
    """Lowercase + collapse whitespace for reliable matching."""
    return re.sub(r"\s+", " ", (text or "").lower().strip())


def _contains_any(text: str, keywords: list[str]) -> Optional[str]:
    """Return first matching keyword or None."""
    t = _normalise(text)
    for kw in keywords:
        if kw in t:
            return kw
    return None


def _extract_domain(email: str) -> str:
    match = re.search(r"@([\w.\-]+)", email)
    return match.group(1).lower() if match else ""


def _is_linkedin_sender(sender: str) -> bool:
    return "linkedin.com" in sender.lower()


def _recipient_count(to_field: str, cc_field: str) -> int:
    """Count total recipients across To + CC headers."""
    combined = f"{to_field},{cc_field}"
    # Each '@' symbol represents one address
    return combined.count("@")


# ─── Main engine ──────────────────────────────────────────────────────────────

class SmartFilterEngine:
    """
    Usage:
        engine = SmartFilterEngine(config, storage)
        result = engine.evaluate(email_data)
        if result:
            # send reply
    """

    def __init__(self, config: dict, storage):
        self.cfg     = config
        self.storage = storage  # any object with .already_replied(sender, msg_id) -> bool

    # ── Public entry point ────────────────────────────────────────────────────

    def evaluate(self, email_data: dict) -> FilterResult:
        """
        email_data keys expected:
            sender      str   "Name <addr@domain.com>"
            subject     str
            body_text   str   (plain-text body)
            to_field    str   (To: header value)
            cc_field    str   (CC: header value, may be empty)
            message_id  str   (RFC 2822 Message-ID)
            date        str   (RFC 2822 Date header)
        """
        sender     = email_data.get("sender", "")
        subject    = email_data.get("subject", "")
        body       = email_data.get("body_text", "")
        to_field   = email_data.get("to_field", "")
        cc_field   = email_data.get("cc_field", "")
        message_id = email_data.get("message_id", "")

        combined_text = f"{subject} {body}"

        # ── Step 1: Hard blocks ───────────────────────────────────────────────
        result = self._hard_block_check(sender)
        if result:
            return result

        # ── Step 2: Bulk email detection ──────────────────────────────────────
        result = self._bulk_check(sender, combined_text, to_field, cc_field)
        if result:
            return result

        # ── Step 3: Business hours gate ───────────────────────────────────────
        result = self._hours_check()
        if result:
            return result

        # ── Step 4: LinkedIn intelligent filter ───────────────────────────────
        if _is_linkedin_sender(sender):
            return self._linkedin_filter(combined_text)

        # ── Step 5: Recruiter / domain / allowlist filter ─────────────────────
        result = self._recruiter_filter(sender, combined_text)
        if not result:
            return result   # rejected

        # ── Step 6: Duplicate guard ───────────────────────────────────────────
        if self.storage.already_replied(sender, message_id):
            return FilterResult(
                accepted=False,
                reason="duplicate — already replied to this message",
            )

        return result   # accepted

    # ── Step implementations ──────────────────────────────────────────────────

    def _hard_block_check(self, sender: str) -> Optional[FilterResult]:
        """Return a *rejected* FilterResult if sender is blocked, else None."""
        s = _normalise(sender)

        # Block self-emails
        if GMAIL_ADDRESS and GMAIL_ADDRESS.lower() in s:
            return FilterResult(False, "self-email blocked")

        # Block known automated patterns
        hit = _contains_any(s, BLOCKED_SENDER_PATTERNS)
        if hit:
            return FilterResult(False, f"automated sender pattern '{hit}' matched")

        return None   # no block

    def _bulk_check(
        self, sender: str, text: str, to_field: str, cc_field: str
    ) -> Optional[FilterResult]:
        """Return rejected result if bulk signals detected, else None."""

        # Multiple recipients = likely a mass-send
        if _recipient_count(to_field, cc_field) > 1:
            return FilterResult(False, "multiple recipients detected (bulk send)")

        hit = _contains_any(text, BULK_SIGNALS)
        if hit:
            return FilterResult(False, f"bulk signal '{hit}' found in email body")

        return None

    def _hours_check(self) -> Optional[FilterResult]:
        """Return rejected result if outside business hours (unless vacation mode)."""
        if self.cfg.get("VACATION_MODE"):
            return None   # vacation mode overrides hours restriction

        start_h, end_h = self.cfg.get("BUSINESS_HOURS", [9, 17])
        current_hour   = datetime.now().hour

        if not (start_h <= current_hour < end_h):
            return FilterResult(
                False,
                f"outside business hours ({start_h}:00–{end_h}:00), "
                f"current hour={current_hour}",
            )
        return None

    def _linkedin_filter(self, text: str) -> FilterResult:
        """
        LinkedIn emails are only accepted when they contain personalisation
        signals, indicating a human reached out rather than a mass alert.
        """
        hit = _contains_any(text, LINKEDIN_PERSONALIZED)
        if hit:
            return FilterResult(
                True,
                f"LinkedIn personalised outreach ('{hit}' found)",
                category="linkedin",
                score=70,
            )
        return FilterResult(
            False,
            "LinkedIn notification rejected — no personalisation signals",
        )

    def _recruiter_filter(self, sender: str, text: str) -> FilterResult:
        """
        Accept if:
          (a) sender is in explicit allowlist, OR
          (b) sender domain matches ALLOWED_DOMAINS, OR
          (c) RECRUITER_MODE is on AND a keyword matched.

        All three checks run even in non-recruiter mode so that
        allowlist / domain-match always works.
        """
        # (a) Explicit allowlist
        for allowed in ALLOWED_SENDERS:
            if allowed.lower() in sender.lower():
                return FilterResult(
                    True,
                    f"sender '{sender}' in allowlist",
                    category="personal",
                    score=90,
                )

        # (b) Domain allowlist
        domain = _extract_domain(sender)
        if domain and domain in [d.lower() for d in ALLOWED_DOMAINS]:
            return FilterResult(
                True,
                f"sender domain '{domain}' in ALLOWED_DOMAINS",
                category="recruiter",
                score=80,
            )

        # (c) Keyword match (recruiter mode only)
        if self.cfg.get("RECRUITER_MODE"):
            hit = _contains_any(text, RECRUITER_KEYWORDS)
            if hit:
                return FilterResult(
                    True,
                    f"recruiter keyword '{hit}' matched",
                    category="recruiter",
                    score=75,
                )
            return FilterResult(
                False,
                "recruiter mode ON — no keyword, domain, or allowlist match",
            )

        # Non-recruiter mode: accept anything that passed prior checks
        return FilterResult(
            True,
            "passed all filters (recruiter mode off)",
            category="other",
            score=50,
        )
