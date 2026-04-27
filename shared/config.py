"""
shared/config.py
────────────────
Central configuration for both email-responder tools.
All secrets are loaded from environment variables — never hard-coded.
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


import os
import json
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()  # Loads .env file from project root if present

# ─── Paths ────────────────────────────────────────────────────────────────────
ROOT_DIR  = Path(__file__).resolve().parent.parent
LOG_FILE  = ROOT_DIR / "auto_reply_log.json"
TOKEN_FILE = ROOT_DIR / "gmail_api" / "token.json"
CREDS_FILE = ROOT_DIR / "gmail_api" / "credentials.json"

# ─── Gmail / IMAP / SMTP Credentials ──────────────────────────────────────────
GMAIL_ADDRESS   = os.getenv("GMAIL_ADDRESS", "")       # your@gmail.com
APP_PASSWORD     = os.getenv("APP_PASSWORD", "")       # Gmail App Password (IMAP/SMTP)
ANTHROPIC_KEY    = os.getenv("DEEPSEEK_API_KEY", "")   # DeepSeek AI key

# ─── Runtime toggles (can be overridden by runtime JSON config) ───────────────
_runtime_cfg_path = ROOT_DIR / "runtime_config.json"

def _load_runtime() -> dict:
    if _runtime_cfg_path.exists():
        with open(_runtime_cfg_path) as f:
            return json.load(f)
    return {}

def get_config() -> dict:
    """
    Returns merged config dict.
    Runtime JSON overrides defaults so you can hot-swap settings
    without restarting the process.
    """
    defaults = {
        "BUSINESS_HOURS":     [9, 17],     # 9 AM – 5 PM local time
        "VACATION_MODE":      True,
        "AI_ENABLED":         True,
        "RECRUITER_MODE":     True,
        "CHECK_INTERVAL_MIN": 5,           # IMAP/SMTP scheduler only
        "GMAIL_LABEL":        "Auto-Replied",
    }
    defaults.update(_load_runtime())
    return defaults

# ─── Allowlist / Domains ──────────────────────────────────────────────────────
ALLOWED_SENDERS: list[str] = [
    # Add explicit recruiter/manager emails here
    # e.g.  "recruiter@pepsico.com"
]

ALLOWED_DOMAINS: list[str] = [
    "pepsico.com",
    "quiktrip.com",
    # Add more trusted domains
]

# ─── Smart Filter constants ───────────────────────────────────────────────────
BLOCKED_SENDER_PATTERNS: list[str] = [
    "no-reply", "noreply", "do-not-reply",
    "automated", "mailer-daemon", "postmaster",
    "bounce", "notifications@", "alerts@",
]

RECRUITER_KEYWORDS: list[str] = [
    "schedule an interview", "phone interview", "video interview",
    "job interview", "interview request", "interview opportunity",
    "job opportunity", "career opportunity", "exciting opportunity",
    "job offer", "work offer", "offer letter",
    "we'd like to connect", "reaching out about",
    "open to new opportunities", "currently hiring",
    "great fit for", "your background",
    "pepsico", "quiktrip",
    
    # ── shorter variants (for real humans) ──
    "interview",        # catches "Follow up re: interview"
    "hiring",
    "position",
    "role",
    "opportunity",
    "recruiter",
    "pepsico", "quiktrip",
]

LINKEDIN_PERSONALIZED: list[str] = [
    "i came across your profile",
    "based on your experience",
    "your background caught",
    "impressed by your work",
]

BULK_SIGNALS: list[str] = [
    "unsubscribe",
    "job alert",
    "job posting",
    "view in browser",
    "email preferences",
    "manage subscriptions",
    "% off",
    "% refund",
    "limited time",
    "special offer",
    "discount",
    "coupon",
    "promo",
    "deal ends",
    "click here",
    "learn more",
]
