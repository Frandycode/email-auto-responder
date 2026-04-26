# 📖 Full Usage Guide

> Smart Auto Email Responder · Built by [Frandy Slueue](https://frandycode.dev)

---

## Table of Contents

1. [Initial Setup](#1-initial-setup)
2. [Gmail API Version — Full Walkthrough](#2-gmail-api-version)
3. [IMAP/SMTP Version — Full Walkthrough](#3-imapsmtp-version)
4. [Configuring the Smart Filter](#4-configuring-the-smart-filter)
5. [AI Response Settings](#5-ai-response-settings)
6. [Testing Your Setup](#6-testing-your-setup)
7. [Running in Production](#7-running-in-production)
8. [Troubleshooting](#8-troubleshooting)

---

## 1. Initial Setup

### 1.1 Clone the repo
```bash
git clone https://github.com/frandycode/email-auto-responder.git
cd email-auto-responder
```

### 1.2 Create virtual environment
```bash
python3 -m venv venv
source venv/bin/activate       # Linux / macOS / WSL2
# venv\Scripts\activate        # Windows CMD
```

### 1.3 Install dependencies
```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 1.4 Set up environment variables
```bash
cp .env.example .env
nano .env
```

| Variable | Description |
|---|---|
| `GMAIL_ADDRESS` | Your Gmail address |
| `APP_PASSWORD` | Gmail App Password (for IMAP/SMTP version) |
| `DEEPSEEK_API_KEY` | DeepSeek API key from [platform.deepseek.com](https://platform.deepseek.com) |
| `NGROK_AUTHTOKEN` | ngrok auth token from [ngrok.com](https://ngrok.com) (Gmail API version only) |

### 1.5 Configure runtime settings
Edit `runtime_config.json`:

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

| Setting | Description |
|---|---|
| `BUSINESS_HOURS` | `[start_hour, end_hour]` in 24h format |
| `VACATION_MODE` | `true` = bypass business hours check |
| `AI_ENABLED` | `true` = DeepSeek AI, `false` = static HTML template |
| `RECRUITER_MODE` | `true` = strict keyword/domain filter |
| `CHECK_INTERVAL_MIN` | Polling interval (IMAP/SMTP version only) |
| `GMAIL_LABEL` | Gmail label applied to replied messages |

> 💡 Changes to `runtime_config.json` take effect on the next email check — no restart needed.

---

## 2. Gmail API Version

### 2.1 Google Cloud Setup

**Enable required APIs:**
1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create or select a project
3. APIs & Services → Library → Enable:
   - **Gmail API**
   - **Cloud Pub/Sub API**

**Create OAuth credentials:**
1. APIs & Services → Credentials → Create Credentials → OAuth 2.0 Client ID
2. Application type: **Desktop app** ← important, not Web app
3. Download JSON → rename to `credentials.json` → place in `gmail_api/`

**Add test user:**
1. APIs & Services → OAuth consent screen
2. Scroll to Test users → Add Users
3. Add your Gmail address → Save

### 2.2 OAuth Authentication

```bash
python3 gmail_api/responder.py --setup
```

**WSL2 flow:**
1. Terminal prints a long `https://accounts.google.com/...` URL
2. Copy it → paste into your **Windows browser**
3. Sign in with your Gmail account → click **Allow**
4. Browser redirects to `localhost` and shows `ERR_CONNECTION_REFUSED` — expected
5. Copy the full URL from the browser address bar (starts with `http://localhost/?code=...`)
6. Paste it at the `STEP 4 — Paste the full URL here` prompt
7. Terminal prints: `✅ Authenticated as: your@gmail.com`
8. `gmail_api/token.json` is saved — re-auth not needed (auto-refreshes)

### 2.3 Pub/Sub + ngrok Setup

**Create Pub/Sub topic:**
1. Cloud Pub/Sub → Topics → Create Topic
2. Topic ID: `gmail-push`
3. Uncheck "Add a default subscription" → Create

**Grant publish permission:**
1. Open the topic → Permissions tab → Add Principal
2. New principal: `gmail-api-push@system.gserviceaccount.com`
3. Role: `Pub/Sub Publisher` → Save

**Set up ngrok:**
```bash
# Store token securely
echo "NGROK_AUTHTOKEN=your_token_here" >> .env
export $(grep -v '^#' .env | xargs)
ngrok config add-authtoken $NGROK_AUTHTOKEN

# Start tunnel — keep this terminal open
ngrok http 8080
```
Copy the `https://xxxx.ngrok-free.app` URL shown in the ngrok output.

**Create push subscription:**
1. Cloud Pub/Sub → Subscriptions → Create Subscription
2. Subscription ID: `gmail-push-sub`
3. Topic: `projects/YOUR_PROJECT/topics/gmail-push`
4. Delivery type: **Push**
5. Endpoint URL: `https://YOUR_NGROK_URL/webhook`
6. Enable authentication: **Off**
7. Enable payload unwrapping: **Off**
8. Acknowledgement deadline: 30 seconds → Create

**Register Gmail watch:**
```bash
python3 - << 'EOF'
import sys; sys.path.insert(0, ".")
from gmail_api.responder import get_gmail_service
service = get_gmail_service()
result = service.users().watch(userId="me", body={
    "labelIds": ["INBOX"],
    "topicName": "projects/YOUR_PROJECT_ID/topics/gmail-push",
}).execute()
print("Watch active!")
print("historyId:", result.get("historyId"))
print("expiration:", result.get("expiration"))
EOF
```

### 2.4 Start the server

```bash
python3 gmail_api/responder.py --serve --port 8080
```

Check the health endpoint to confirm it's running:
```
https://YOUR_NGROK_URL/health
```
Expected response: `{"service": "gmail-auto-responder", "status": "healthy"}`

### 2.5 Weekly watch renewal

Gmail watch expires every 7 days. The `renew_watch.py` script stops the old watch and registers a new one:

```bash
# Run manually
python3 gmail_api/renew_watch.py

# Set up weekly cron (every Monday 9 AM)
crontab -e
# Add this line:
0 9 * * 1 cd ~/email-auto-responder && /home/YOUR_USER/email-auto-responder/venv/bin/python3 gmail_api/renew_watch.py

# Start cron service (WSL2)
sudo service cron start
```

---

## 3. IMAP/SMTP Version

### 3.1 Enable IMAP in Gmail
1. Gmail → Settings → See all settings
2. Forwarding and POP/IMAP tab
3. IMAP Access → **Enable IMAP** → Save Changes

### 3.2 Generate App Password
1. Google Account → Security
2. 2-Step Verification → App passwords
3. Select app: Mail → Select device: Other → name it `email-responder`
4. Copy the 16-character password
5. Add to `.env`:
   ```
   APP_PASSWORD=xxxx xxxx xxxx xxxx
   ```

### 3.3 Run

**Single check (for cron):**
```bash
python3 imap_smtp/responder.py --once
```

**Continuous with built-in scheduler:**
```bash
python3 imap_smtp/responder.py
```

**Custom polling interval:**
```bash
python3 imap_smtp/responder.py --interval 10
```

**Cron setup (every 5 min):**
```bash
crontab -e
# Add:
*/5 * * * * cd ~/email-auto-responder && /home/YOUR_USER/email-auto-responder/venv/bin/python3 imap_smtp/responder.py --once
```

---

## 4. Configuring the Smart Filter

Open `shared/config.py` to customise filtering behaviour.

### Allowlist — always reply
```python
ALLOWED_SENDERS = [
    "recruiter@company.com",
    "hiring@startup.io",
]

ALLOWED_DOMAINS = [
    "pepsico.com",
    "quiktrip.com",
    "google.com",
]
```

### Recruiter keywords
```python
RECRUITER_KEYWORDS = [
    "schedule an interview",
    "phone interview",
    "job opportunity",
    "offer letter",
    # add your own...
]
```

### Block additional senders
```python
BLOCKED_SENDER_PATTERNS = [
    "no-reply",
    "noreply",
    "do-not-reply",
    "automated",
    # add your own...
]
```

### Block bulk signals
```python
BULK_SIGNALS = [
    "unsubscribe",
    "% off",
    "discount",
    # add your own...
]
```

---

## 5. AI Response Settings

### Enable / Disable AI
Edit `runtime_config.json`:
```json
{ "AI_ENABLED": true }   // DeepSeek generates reply
{ "AI_ENABLED": false }  // Uses static HTML template
```

### DeepSeek API key
Get a key at [platform.deepseek.com](https://platform.deepseek.com) → API Keys → Create.
Add to `.env`:
```
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxx
```

### Estimated cost
- ~450 tokens per reply
- ~$0.0003 per reply at DeepSeek pricing
- $5 credit lasts months at typical recruiter volume

---

## 6. Testing Your Setup

### Test a single message (Gmail API version)

Get a Gmail message ID from the URL when viewing an email:
```
https://mail.google.com/mail/u/0/#inbox/19dc956aa3b49363
                                               ↑ this is the message ID
```

**Dry run (preview only — nothing sent, nothing stored):**
```bash
python3 gmail_api/responder.py --test "19dc956aa3b49363" --dry-run
```

**Live run (actually sends the reply):**
```bash
python3 gmail_api/responder.py --test "19dc956aa3b49363"
```

**Clear the reply log** (if testing the same message multiple times):
```bash
echo "{}" > auto_reply_log.json
```

### Test IMAP/SMTP version
```bash
python3 imap_smtp/responder.py --once
```
Watch the logs — each email shows `ACCEPT` or `REJECT` with the reason.

### End-to-end real-time test (Gmail API version)
1. Start ngrok: `ngrok http 8080`
2. Start Flask: `python3 gmail_api/responder.py --serve --port 8080`
3. Send an email to yourself from another account with subject `Interview Opportunity`
4. Watch the Flask terminal — pipeline logs appear within seconds

---

## 7. Running in Production

### Gmail API version
For production, replace ngrok with a real server URL. Options:
- **Railway** (free tier) — deploy the Flask app, set environment variables, use the Railway URL as the Pub/Sub endpoint
- **Render** (free tier) — similar to Railway
- **VPS** (DigitalOcean, Linode) — full control, run with `gunicorn`

Replace the Pub/Sub subscription endpoint with your production URL, then run:
```bash
python3 gmail_api/renew_watch.py  # re-register watch with new URL
```

### IMAP/SMTP version
Runs anywhere Python runs — no public URL needed. Deploy to any VPS or cloud VM:
```bash
# With cron
*/5 * * * * cd /app && /app/venv/bin/python3 imap_smtp/responder.py --once

# With systemd (always-on)
# Create /etc/systemd/system/email-responder.service
```

---

## 8. Troubleshooting

### `ModuleNotFoundError: No module named 'flask'`
Virtual environment not active. Run:
```bash
source venv/bin/activate
```

### `DEEPSEEK_API_KEY not set` / falling back to static template
Check your `.env` file has `DEEPSEEK_API_KEY=sk-...` with no quotes or spaces.

### `duplicate — already replied to this message`
The message ID is already in `auto_reply_log.json`. Clear it for testing:
```bash
echo "{}" > auto_reply_log.json
```

### Gmail API: `Only one user push notification client allowed`
Stop the existing watch before renewing:
```bash
python3 gmail_api/renew_watch.py  # handles stop + renew automatically
```

### IMAP: `socket error: [SSL: BAD_LENGTH]`
Gmail closed the idle IMAP connection. Fixed in v1 — the responder reconnects per message.

### Gmail API: `ssl.SSLError: internal error`
WSL2 SSL certificate issue. Fixed in v1 via `certifi` CA bundle. Make sure `certifi` is installed:
```bash
pip install certifi
```

### WSL2: `ERR_CONNECTION_REFUSED` during OAuth
This is **expected** — copy the full URL from the browser address bar and paste it at the `STEP 4` prompt in the terminal.

### ngrok URL changed after restart
Update the Pub/Sub subscription endpoint with the new URL via Google Cloud Console → Pub/Sub → Subscriptions → edit endpoint URL.

### `malloc(): unsorted double linked list corrupted` crash
httplib2 concurrent access crash. Fixed in v1 via threading lock + `threaded=False` on Flask server. Make sure you have the latest `gmail_api/responder.py`.
