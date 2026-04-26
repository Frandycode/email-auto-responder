# 📧 Smart Auto Email Responder

> Built by **Frandy Slueue** · Software Engineer · Security · IT Operations · Tulsa, OK & Dallas, TX
> 🌐 [frandycode.dev](https://frandycode.dev) · 💼 [github.com/frandycode](https://github.com/frandycode)

Two production-grade intelligent email auto-responder tools built in Python.
Selectively replies to recruiters, managers, and targeted outreach using
AI-generated responses — ignoring bulk email, notifications, and spam.

| | Gmail API Version | IMAP/SMTP Version |
|---|---|---|
| **Trigger** | Real-time (Pub/Sub webhook) | Scheduled polling |
| **Auth** | OAuth2 (`credentials.json`) | Gmail App Password |
| **Best for** | Always-on / real-time | Cron / Task Scheduler |
| **Entry point** | `gmail_api/responder.py` | `imap_smtp/responder.py` |

---

## 📁 Project Structure

```
email-auto-responder/
│
├── shared/                      ← Core engine (used by BOTH tools)
│   ├── config.py                ← Allowlists, blocked patterns, env vars
│   ├── filter_engine.py         ← 6-stage smart filtering pipeline
│   ├── ai_engine.py             ← DeepSeek AI reply generator + HTML template
│   └── storage.py               ← HybridStorage (local JSON + Gmail label)
│
├── gmail_api/                   ← Tool 1: OAuth2 + Flask webhook server
│   ├── responder.py
│   └── renew_watch.py           ← Weekly Gmail watch renewal script
│
├── imap_smtp/                   ← Tool 2: IMAP + SMTP + schedule loop
│   └── responder.py
│
├── docs/
│   ├── AUTHOR.md                ← Developer profile
│   ├── TECH.md                  ← Tech stack & architecture
│   └── GUIDE.md                 ← Full usage guide
│
├── runtime_config.json          ← Hot-swappable runtime settings
├── .env.example                 ← Environment variable template
├── requirements.txt
└── .gitignore
```

---

## 🚀 Quick Start

### 1. Clone and create virtual environment
```bash
git clone https://github.com/frandycode/email-auto-responder.git
cd email-auto-responder
python3 -m venv venv
source venv/bin/activate
```

### 2. Install dependencies
```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure environment
```bash
cp .env.example .env
nano .env
```
Fill in:
```
GMAIL_ADDRESS=your.email@gmail.com
APP_PASSWORD=xxxx xxxx xxxx xxxx
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxx
```

### 4. Edit runtime settings
`runtime_config.json` is hot-swappable — changes apply without restarting:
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

### 5. Customize allowlists
Open `shared/config.py`:
```python
ALLOWED_SENDERS = ["recruiter@company.com"]
ALLOWED_DOMAINS = ["pepsico.com", "quiktrip.com"]
```

---

## Tool 1 — Gmail API Version

### Prerequisites
1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project → Enable **Gmail API** and **Cloud Pub/Sub API**
3. APIs & Services → Credentials → **Create Credentials → OAuth 2.0 Client ID**
4. Application type: **Desktop app** (not Web app)
5. Download JSON → rename to `credentials.json` → place in `gmail_api/`
6. OAuth Consent Screen → Add yourself as a **Test user**

### First-time OAuth setup

> ⚠️ **WSL2 users:** The browser cannot auto-open. The setup prints a URL — paste it into your Windows browser manually.

```bash
python3 gmail_api/responder.py --setup
```

1. Copy the printed URL → open in Windows browser → sign in → click Allow
2. Browser shows `ERR_CONNECTION_REFUSED` — that is expected
3. Copy the full `http://localhost/?code=...` URL from the browser address bar
4. Paste it at the `STEP 4` prompt in the terminal
5. `token.json` is saved — authenticated ✅

### Set up Pub/Sub + ngrok

**Create Pub/Sub topic** (Google Cloud Console):
1. Cloud Pub/Sub → Topics → Create Topic
2. Topic ID: `gmail-push`, uncheck default subscription → Create
3. Open topic → Permissions → Add Principal:
   - Principal: `gmail-api-push@system.gserviceaccount.com`
   - Role: `Pub/Sub Publisher`

**Install ngrok** (exposes local server):
```bash
echo "NGROK_AUTHTOKEN=your_token" >> .env
export $(grep -v '^#' .env | xargs)
ngrok config add-authtoken $NGROK_AUTHTOKEN
ngrok http 8080   # keep running in separate terminal
```

**Create push subscription**:
1. Cloud Pub/Sub → Subscriptions → Create
2. ID: `gmail-push-sub` · Topic: `gmail-push`
3. Delivery type: **Push** · Endpoint: `https://YOUR_NGROK_URL/webhook`
4. Auth: Off · Payload unwrapping: Off → Create

**Register Gmail watch**:
```bash
python3 - << 'EOF'
import sys; sys.path.insert(0, ".")
from gmail_api.responder import get_gmail_service
service = get_gmail_service()
result = service.users().watch(userId="me", body={
    "labelIds": ["INBOX"],
    "topicName": "projects/YOUR_PROJECT_ID/topics/gmail-push",
}).execute()
print("Watch active! historyId:", result.get("historyId"))
EOF
```

> ⚠️ Gmail watch expires every **7 days** — renew weekly with the cron job below.

### Start webhook server
```bash
python3 gmail_api/responder.py --serve --port 8080
```

### Test with dry run (no email sent)
```bash
# Get message ID from Gmail URL: mail.google.com/mail/u/0/#inbox/MESSAGE_ID_HERE
python3 gmail_api/responder.py --test "MESSAGE_ID" --dry-run
```

### Weekly watch renewal
```bash
# Run manually
python3 gmail_api/renew_watch.py

# Auto-renew every Monday 9 AM
crontab -e
# Add:
0 9 * * 1 cd ~/email-auto-responder && /path/to/venv/bin/python3 gmail_api/renew_watch.py
```

---

## Tool 2 — IMAP/SMTP Version

### Prerequisites
1. Enable **IMAP** in Gmail → Settings → Forwarding and POP/IMAP → Enable IMAP
2. Generate **App Password**: Google Account → Security → 2-Step Verification → App passwords
3. Add to `.env` as `APP_PASSWORD`

### Run once
```bash
python3 imap_smtp/responder.py --once
```

### Run continuously
```bash
python3 imap_smtp/responder.py
```

### Cron scheduling (every 5 min)
```bash
crontab -e
# Add:
*/5 * * * * cd ~/email-auto-responder && /path/to/venv/bin/python3 imap_smtp/responder.py --once
```

---

## 🧠 Smart Filter Decision Flow

```
New Email
      │
      ▼
Hard Block? ─────────────────────────────────────────────► REJECT
(self-email, no-reply, noreply, automated, mailer-daemon)
      │
      ▼
Bulk Signal? ────────────────────────────────────────────► REJECT
(multi-recipient, unsubscribe, % off, discount, promo)
      │
      ▼
Business Hours 9-5? ─────────────────────────────────────► REJECT
(skipped when VACATION_MODE = true)
      │
      ▼
LinkedIn Sender?
      ├─ Personalised signal → ACCEPT (score: 70)
      └─ No signal ──────────► REJECT
      │
      ▼
Recruiter Filter
      ├─ ALLOWED_SENDERS match ─► ACCEPT (score: 90)
      ├─ ALLOWED_DOMAINS match ─► ACCEPT (score: 80)
      ├─ Keyword match ──────────► ACCEPT (score: 75)
      └─ No match ───────────────► REJECT
      │
      ▼
Already replied? ────────────────────────────────────────► REJECT
      │
      ▼
Generate reply (DeepSeek AI or static HTML template)
      │
      ▼
Send via Gmail API / SMTP
      │
      ▼
Log to auto_reply_log.json + apply "Auto-Replied" Gmail label
```

---

## 🤖 AI Integration

| Setting | Behavior |
|---|---|
| `AI_ENABLED: true` | DeepSeek generates a contextual reply from sender name, subject, and body snippet |
| `AI_ENABLED: false` | Uses built-in professional HTML template — zero API cost |

**Provider:** [DeepSeek](https://platform.deepseek.com) (`deepseek-chat`)
**Cost:** ~$0.0003 per reply — $5 lasts months at typical recruiter volume.

---

## 💾 Storage

### `auto_reply_log.json`
```json
{
  "sender@domain.com|<message-id>": {
    "sender": "John Doe <sender@domain.com>",
    "subject": "Interview Opportunity",
    "replied_at": "2025-01-15T14:30:00+00:00",
    "category": "recruiter",
    "ai_used": true,
    "score": 75
  }
}
```

### Gmail label
Every replied message gets `Auto-Replied` label in Gmail for visual tracking.

---

## 🔐 Security

- `.env`, `credentials.json`, `token.json` are all excluded from git
- Use **App Passwords** for IMAP/SMTP — never your real Gmail password
- Use **OAuth2 Desktop app** credentials for the Gmail API version
- `OAUTHLIB_INSECURE_TRANSPORT` is scoped only to the OAuth setup function

---

## 🛠️ CLI Reference

```bash
# Gmail API version
python3 gmail_api/responder.py --setup                        # First-time OAuth
python3 gmail_api/responder.py --serve --port 8080            # Start server
python3 gmail_api/responder.py --test <msg_id>                # Process message
python3 gmail_api/responder.py --test <msg_id> --dry-run      # Preview only

# IMAP/SMTP version
python3 imap_smtp/responder.py                                # Continuous
python3 imap_smtp/responder.py --once                         # Single run
python3 imap_smtp/responder.py --interval 10                  # Custom interval
```

---

## 🚀 Future Enhancements

- [ ] AI classification scoring (0–100 priority per email)
- [ ] Web dashboard for reply log analytics
- [ ] `--dry-run` for IMAP/SMTP version
- [ ] Multi-account support
- [ ] Slack / Discord notification on high-priority emails

---

## 📄 Documentation

- [AUTHOR.md](docs/AUTHOR.md) — Developer profile
- [TECH.md](docs/TECH.md) — Tech stack & architecture decisions
- [GUIDE.md](docs/GUIDE.md) — Full step-by-step usage guide
