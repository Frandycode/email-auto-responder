# 📧 Smart Auto Email Responder

Two production-grade intelligent email auto-responder tools built in Python.

| | Gmail API Version | IMAP/SMTP Version |
|---|---|---|
| **Trigger** | Real-time (webhook push) | Scheduled polling |
| **Auth** | OAuth2 | App Password |
| **Best for** | Always-on server | Cron / Task Scheduler |
| **Entry point** | `gmail_api/responder.py` | `imap_smtp/responder.py` |

---

## Project Structure

```
email-auto-responder/
│
├── shared/                     ← Shared core (used by both tools)
│   ├── config.py               ← Central config + allowlists
│   ├── filter_engine.py        ← Smart filtering pipeline
│   ├── ai_engine.py            ← AI reply generator (Anthropic Claude)
│   └── storage.py              ← Hybrid storage (local JSON + Gmail label)
│
├── gmail_api/                  ← Tool 1: Gmail API + Flask webhook
│   └── responder.py
│
├── imap_smtp/                  ← Tool 2: IMAP/SMTP + schedule loop
│   └── responder.py
│
├── runtime_config.json         ← Hot-swappable runtime settings
├── .env.example                ← Environment variable template
├── requirements.txt
└── .gitignore
```

---

## 🚀 Quick Start

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure environment
```bash
cp .env.example .env
# Edit .env and fill in your credentials
```

### 3. Edit runtime settings
Open `runtime_config.json` and adjust:
```json
{
  "BUSINESS_HOURS": [9, 17],
  "VACATION_MODE": false,
  "AI_ENABLED": true,
  "RECRUITER_MODE": true,
  "CHECK_INTERVAL_MIN": 5,
  "GMAIL_LABEL": "Auto-Replied"
}
```

### 4. Customize allowlists
Open `shared/config.py` and update:
```python
ALLOWED_SENDERS = ["recruiter@company.com"]
ALLOWED_DOMAINS = ["pepsico.com", "quiktrip.com"]
```

---

## Tool 1 — Gmail API Version

### Prerequisites
1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project → Enable **Gmail API**
3. OAuth 2.0 → Desktop app → Download `credentials.json`
4. Place `credentials.json` in `gmail_api/`
5. Set up a **Cloud Pub/Sub** topic + push subscription pointing to your server

### First-time setup (OAuth flow)
```bash
python gmail_api/responder.py --setup
```
This opens your browser, asks for Gmail permissions, and saves `token.json`.

### Start webhook server
```bash
python gmail_api/responder.py --serve --port 8080
```

### Test with a real message ID
```bash
python gmail_api/responder.py --test <gmail_message_id>
```

### Set up Gmail push notifications
After deploying to a server with a public URL:
```bash
gcloud pubsub subscriptions create gmail-push \
  --topic=projects/YOUR_PROJECT/topics/gmail \
  --push-endpoint=https://your-domain.com/webhook
```

---

## Tool 2 — IMAP/SMTP Version

### Prerequisites
1. Enable **IMAP** in Gmail: Settings → See all settings → Forwarding and POP/IMAP
2. Generate a **Gmail App Password**: Google Account → Security → App passwords
3. Add the app password to your `.env` as `APP_PASSWORD`

### Run continuously (built-in scheduler)
```bash
python imap_smtp/responder.py
```

### Run once (for cron / Task Scheduler)
```bash
python imap_smtp/responder.py --once
```

### Scheduling

**Linux/macOS (cron) — every 5 minutes:**
```cron
*/5 * * * * /usr/bin/python3 /full/path/to/imap_smtp/responder.py --once
```

**Windows Task Scheduler:**
- Trigger: Repeat every 5 minutes, indefinitely
- Action: `python C:\path\to\imap_smtp\responder.py --once`

---

## 🧠 Smart Filter Decision Flow

```
New Email
    │
    ▼
Hard Block? (self, no-reply, automated) ──► REJECT
    │
    ▼
Bulk Signals? (multi-recipient, unsubscribe) ──► REJECT
    │
    ▼
Business Hours? (unless VACATION_MODE=true) ──► REJECT if outside
    │
    ▼
LinkedIn Sender?
    ├─ Personalised signals → ACCEPT (category: linkedin)
    └─ No signals ──────────► REJECT
    │
    ▼
Recruiter Filter
    ├─ In allowlist ────────► ACCEPT (score: 90)
    ├─ Allowed domain ──────► ACCEPT (score: 80)
    ├─ Keyword match ───────► ACCEPT (score: 75)
    └─ No match ────────────► REJECT
    │
    ▼
Already replied? ──► REJECT (duplicate guard)
    │
    ▼
Generate reply (AI or static template)
    │
    ▼
Send via Gmail API / SMTP
    │
    ▼
Log to auto_reply_log.json + apply Gmail label
```

---

## 🤖 AI Toggle

| Setting | Behavior |
|---|---|
| `AI_ENABLED: true` | Calls Anthropic Claude to write a contextual reply based on the sender's name, subject, and body snippet |
| `AI_ENABLED: false` | Uses the built-in professional HTML template (no API calls) |

Change the toggle in `runtime_config.json` — the change takes effect on the next email check without restarting.

---

## 💾 Storage

### Local log (`auto_reply_log.json`)
```json
{
  "sender@domain.com|<message-id>": {
    "sender": "John Doe <sender@domain.com>",
    "subject": "Exciting opportunity",
    "replied_at": "2025-01-15T14:30:00+00:00",
    "category": "recruiter",
    "ai_used": true,
    "score": 75
  }
}
```

### Gmail label
Every replied-to message gets the `Auto-Replied` label applied in your Gmail inbox for visual tracking.

---

## 🔐 Security Best Practices

- **Never** commit `.env`, `credentials.json`, or `token.json`
- Use **App Passwords** (not your real Gmail password) for IMAP/SMTP
- Use **OAuth2** (not App Passwords) for the Gmail API version
- Rotate credentials if accidentally exposed
- The `.gitignore` already excludes all sensitive files

---

## 🚀 Future Enhancements

- [ ] AI classification scoring (0–100 priority ranking per email)
- [ ] Web dashboard for reply log analytics
- [ ] Email priority ranking system
- [ ] Multi-account support
- [ ] Slack / webhook notification on high-priority emails
