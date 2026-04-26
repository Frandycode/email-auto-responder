# 🔧 Tech Stack & Architecture

> Smart Auto Email Responder · Built by [Frandy Slueue](https://frandycode.dev)

---

## Stack Overview

| Layer | Gmail API Version | IMAP/SMTP Version |
|---|---|---|
| **Language** | Python 3.12 | Python 3.12 |
| **Email read** | Gmail API v1 | imaplib (IMAP SSL) |
| **Email send** | Gmail API v1 | smtplib (SMTP TLS) |
| **Auth** | OAuth2 via google-auth-oauthlib | Gmail App Password |
| **Web server** | Flask 3.x | — |
| **Webhook** | Google Cloud Pub/Sub + ngrok | — |
| **Scheduler** | — | schedule library |
| **AI** | DeepSeek `deepseek-chat` via OpenAI SDK | same |
| **HTTP client** | httplib2 + certifi (SSL fix) | smtplib stdlib |
| **Storage** | Local JSON + Gmail label | same |
| **Config** | python-dotenv + runtime JSON | same |

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                        GMAIL INBOX                              │
└──────────────────────────┬──────────────────────────────────────┘
                           │ new email arrives
          ┌────────────────┴────────────────┐
          │                                 │
          ▼                                 ▼
  ┌───────────────┐                ┌────────────────┐
  │  GMAIL API    │                │  IMAP (SSL)    │
  │  Pub/Sub push │                │  poll every 5m │
  └───────┬───────┘                └───────┬────────┘
          │                                │
          ▼                                │
  ┌───────────────┐                        │
  │  Flask /      │                        │
  │  webhook      │                        │
  └───────┬───────┘                        │
          │                                │
          └──────────────┬─────────────────┘
                         │
                         ▼
              ┌──────────────────────┐
              │   shared/            │
              │   filter_engine.py   │  ← 6-stage pipeline
              └──────────┬───────────┘
                         │ ACCEPT
                         ▼
              ┌──────────────────────┐
              │   shared/            │
              │   ai_engine.py       │  ← DeepSeek or static HTML
              └──────────┬───────────┘
                         │
                         ▼
              ┌──────────────────────┐
              │  Send reply          │
              │  Gmail API / SMTP    │
              └──────────┬───────────┘
                         │
                         ▼
              ┌──────────────────────┐
              │   shared/            │
              │   storage.py         │  ← JSON log + Gmail label
              └──────────────────────┘
```

---

## Module Breakdown

### `shared/config.py`
Central configuration loaded by both tools. All secrets via `python-dotenv`.
Defines allowlists, blocked sender patterns, recruiter keywords, and bulk signals.
`get_config()` re-reads `runtime_config.json` on every call — enabling hot-swap of
`AI_ENABLED`, `VACATION_MODE`, `RECRUITER_MODE` without restart.

### `shared/filter_engine.py`
6-stage smart filtering pipeline returning a typed `FilterResult` dataclass with
`accepted`, `reason`, `category`, and `score` fields. Stages:
1. Hard block (self, no-reply, automated patterns)
2. Bulk signal detection (multi-recipient, unsubscribe, marketing language)
3. Business hours gate (bypassed in vacation mode)
4. LinkedIn intelligent filter (personalisation signals required)
5. Recruiter/domain/allowlist filter
6. Duplicate guard (delegates to storage)

### `shared/ai_engine.py`
Uses the OpenAI-compatible DeepSeek SDK. Generates contextual replies from
sender name, subject, and body snippet. Falls back to a static professional
HTML template if the API is unavailable or `AI_ENABLED=false`. Both paths
return an identical `(plain_text, html_body)` tuple so callers never branch.

### `shared/storage.py`
`HybridStorage` facade wrapping:
- `LocalStorage` — atomic JSON file writes with threading lock, O(1) duplicate lookup
- `GmailLabelStorage` — applies `Auto-Replied` label asynchronously in a daemon thread
  so it never blocks the reply path

### `gmail_api/responder.py`
Flask micro-server with two routes: `POST /webhook` and `GET /health`.
Uses `certifi` CA bundle to fix `httplib2` SSL errors in WSL2.
Threading lock + historyId deduplication set prevent concurrent httplib2 crashes
from Pub/Sub's duplicate delivery behaviour.
`threaded=False` on Flask dev server as a secondary safety net.

### `imap_smtp/responder.py`
IMAP connection is opened fresh per-message to avoid Gmail's ~60s idle timeout
dropping the SSL socket mid-processing. SMTP uses STARTTLS on port 587.

---

## Key Design Decisions

**`FilterResult` dataclass over bare booleans**
Returns `accepted`, `reason`, `category`, and `score` — future analytics and
dashboard work require zero refactoring.

**Hot-swappable `runtime_config.json`**
`get_config()` reads the file on every invocation. Toggle `VACATION_MODE` or
`AI_ENABLED` mid-run without touching code or restarting the process.

**DeepSeek over Anthropic**
OpenAI-compatible API, free tier available, `deepseek-chat` model performs
comparably to GPT-4o class for email reply generation at a fraction of the cost.

**Graceful AI fallback**
`AIEngine` catches all exceptions and returns the static HTML template.
The caller never handles the fallback — replies always go out.

**Per-message IMAP reconnect**
Slower but eliminates the `[SSL: BAD_LENGTH]` crash caused by Gmail closing
idle connections after 60 seconds on large mailboxes.

**`certifi` CA bundle for httplib2**
WSL2's system SSL certificates can conflict with Python's httplib2 in some
configurations. Pinning to certifi's bundle resolves the `ssl.SSLError: internal error`.

---

## Dependencies

```
python-dotenv      ← Environment variable loading
openai             ← DeepSeek API (OpenAI-compatible)
google-api-python-client  ← Gmail API
google-auth-httplib2      ← OAuth2 + httplib2 bridge
google-auth-oauthlib      ← OAuth2 Desktop app flow
certifi            ← SSL CA bundle (WSL2 fix)
flask              ← Webhook server (Gmail API version)
schedule           ← Polling scheduler (IMAP/SMTP version)
```

---

## Security Notes

- OAuth2 `token.json` auto-refreshes using the stored `refresh_token` — no re-auth needed after setup
- `OAUTHLIB_INSECURE_TRANSPORT=1` is set only inside the OAuth setup function scope, not globally
- App Passwords are scoped to a single application and can be revoked independently
- All secrets loaded from `.env` at runtime — never hardcoded
