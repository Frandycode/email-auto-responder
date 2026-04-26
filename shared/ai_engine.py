"""
shared/ai_engine.py
────────────────────
AI-powered response generator using Anthropic Claude.

When AI_ENABLED = True  → contextual reply generated from subject + snippet
When AI_ENABLED = False → professional static HTML template returned

Both paths return the same (plain_text, html_body) tuple so callers
never need to branch on the toggle.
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

import logging
import textwrap
from typing import Optional

import openai

from shared.config import ANTHROPIC_KEY, GMAIL_ADDRESS

# DeepSeek uses OpenAI-compatible API — reuse the same key config
DEEPSEEK_KEY = ANTHROPIC_KEY  # rename in .env to DEEPSEEK_API_KEY if preferred

logger = logging.getLogger(__name__)

# ─── Static fallback template ─────────────────────────────────────────────────

_STATIC_PLAIN = """\
Thank you for reaching out!

I appreciate you taking the time to contact me. I have received your message
and will review it carefully. If this requires my attention, I will get back
to you as soon as possible — typically within 1–2 business days.

Best regards,
Frandy Slueue
Software Engineer · Security · IT Operations
Portfolio: https://frandycode.dev
"""

_STATIC_HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
                   Helvetica, Arial, sans-serif;
      background: #f4f6f8;
      margin: 0; padding: 0;
    }}
    .wrapper {{
      max-width: 600px;
      margin: 40px auto;
      background: #ffffff;
      border-radius: 10px;
      overflow: hidden;
      box-shadow: 0 4px 20px rgba(0,0,0,0.08);
    }}
    .header {{
      background: linear-gradient(135deg, #1a1a2e 0%, #16213e 60%, #0f3460 100%);
      padding: 32px 40px;
      color: #ffffff;
    }}
    .header h1 {{
      margin: 0;
      font-size: 22px;
      font-weight: 700;
      letter-spacing: -0.3px;
    }}
    .header p {{
      margin: 6px 0 0;
      font-size: 13px;
      opacity: 0.7;
    }}
    .body {{
      padding: 36px 40px;
      color: #2d3748;
      font-size: 15px;
      line-height: 1.7;
    }}
    .body p {{ margin: 0 0 16px; }}
    .divider {{
      height: 1px;
      background: #e2e8f0;
      margin: 24px 0;
    }}
    .sig {{
      font-size: 13px;
      color: #718096;
    }}
    .sig a {{
      color: #4299e1;
      text-decoration: none;
    }}
    .footer {{
      background: #f7fafc;
      border-top: 1px solid #e2e8f0;
      padding: 16px 40px;
      font-size: 12px;
      color: #a0aec0;
      text-align: center;
    }}
  </style>
</head>
<body>
  <div class="wrapper">
    <div class="header">
      <h1>Thanks for reaching out! 👋</h1>
      <p>Auto-reply from Frandy Slueue · Software Engineer</p>
    </div>
    <div class="body">
      <p>Hi,</p>
      <p>
        I appreciate you taking the time to contact me. I have received your
        message and will review it carefully.
      </p>
      <p>
        If your message requires my attention, I will respond as soon as
        possible — typically <strong>within 1–2 business days</strong>.
      </p>
      <div class="divider"></div>
      <div class="sig">
        <strong>Frandy Slueue</strong><br/>
        Software Engineer · Security · IT Operations<br/>
        Atlas School of Tulsa · Tulsa, OK & Dallas, TX<br/>
        🌐 <a href="https://frandycode.dev">frandycode.dev</a> &nbsp;|&nbsp;
        💼 <a href="https://github.com/frandycode">GitHub</a>
      </div>
    </div>
    <div class="footer">
      This is an automated reply. Please expect a personal response shortly.
    </div>
  </div>
</body>
</html>
"""

# ─── AI engine ────────────────────────────────────────────────────────────────

class AIEngine:
    """
    Generates email replies.

    Parameters
    ----------
    enabled : bool
        Whether to use the Anthropic API.  When False, always returns
        the static HTML template without any API calls.
    """

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._client: Optional[openai.OpenAI] = None

        if enabled:
            if not DEEPSEEK_KEY:
                logger.warning(
                    "AI_ENABLED=True but DEEPSEEK_API_KEY is not set. "
                    "Falling back to static template."
                )
                self.enabled = False
            else:
                # DeepSeek uses an OpenAI-compatible API endpoint
                self._client = openai.OpenAI(
                    api_key=DEEPSEEK_KEY,
                    base_url="https://api.deepseek.com",
                )

    # ── Public API ────────────────────────────────────────────────────────────

    def generate(
        self,
        sender_name: str,
        subject: str,
        body_snippet: str,
        category: str = "other",
    ) -> tuple[str, str]:
        """
        Returns (plain_text, html_body).

        Parameters
        ----------
        sender_name   : Display name extracted from From: header
        subject       : Email subject line
        body_snippet  : First ~300 chars of the email body
        category      : recruiter | linkedin | personal | other
        """
        if not self.enabled:
            return _STATIC_PLAIN, _STATIC_HTML

        try:
            return self._ai_generate(sender_name, subject, body_snippet, category)
        except Exception as exc:
            logger.error("AI generation failed (%s) — using static template", exc)
            return _STATIC_PLAIN, _STATIC_HTML

    # ── Internal ──────────────────────────────────────────────────────────────

    def _build_prompt(
        self,
        sender_name: str,
        subject: str,
        body_snippet: str,
        category: str,
    ) -> str:
        category_hints = {
            "recruiter": (
                "The sender is a recruiter or hiring manager. "
                "Express genuine interest in learning more about the role, "
                "mention your software engineering background, "
                "and confirm your availability for a call."
            ),
            "linkedin": (
                "The sender reached out via LinkedIn with a personalised message. "
                "Respond warmly, thank them for the personalised note, and "
                "express openness to connecting."
            ),
            "personal": (
                "This appears to be a direct personal or professional contact. "
                "Keep the tone warm and professional."
            ),
            "other": (
                "Respond professionally and thank them for reaching out."
            ),
        }
        hint = category_hints.get(category, category_hints["other"])

        return textwrap.dedent(f"""
            You are writing a professional auto-reply email on behalf of
            Frandy Slueue, a Software Engineer · Security · IT Operations based in Tulsa, OK & Dallas, TX.
            Portfolio: https://frandycode.dev  |  GitHub: frandycode

            ─── Incoming Email ───────────────────────────────────────────────
            From    : {sender_name}
            Subject : {subject}
            Snippet : {body_snippet[:400]}
            ─────────────────────────────────────────────────────────────────

            Context: {hint}

            Write a reply that:
            • Opens with a friendly, non-generic greeting using the sender's
              first name if available (otherwise "Hi there")
            • Acknowledges the specific subject or context briefly
            • Is concise — 3 to 5 short paragraphs max
            • Ends with a professional sign-off including Frandy's name,
              title, and portfolio URL
            • Has a natural, human-written tone (not robotic)
            • Does NOT include a subject line — body only

            Return ONLY the plain-text body of the reply. No markdown,
            no HTML tags, no extra commentary.
        """).strip()

    def _ai_generate(
        self,
        sender_name: str,
        subject: str,
        body_snippet: str,
        category: str,
    ) -> tuple[str, str]:
        prompt = self._build_prompt(sender_name, subject, body_snippet, category)

        if self._client is None:
            logger.error("AI client is None — falling back to static template")
            return _STATIC_PLAIN, _STATIC_HTML

        response = self._client.chat.completions.create(
            model="deepseek-chat",
            max_tokens=600,
            messages=[{"role": "user", "content": prompt}],
        )

        content = response.choices[0].message.content
        plain_text = content.strip() if content is not None else _STATIC_PLAIN
        html_body  = self._wrap_html(plain_text)

        logger.info("AI generated reply (%d chars)", len(plain_text))
        return plain_text, html_body

    @staticmethod
    def _wrap_html(plain_text: str) -> str:
        """Convert plain text reply into the styled HTML template."""
        # Convert paragraphs → <p> tags
        paragraphs = [p.strip() for p in plain_text.split("\n\n") if p.strip()]
        body_html  = "\n".join(f"      <p>{p.replace(chr(10), '<br/>')}</p>" for p in paragraphs)

        return f"""\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
                   Helvetica, Arial, sans-serif;
      background: #f4f6f8; margin: 0; padding: 0;
    }}
    .wrapper {{
      max-width: 600px; margin: 40px auto; background: #fff;
      border-radius: 10px; overflow: hidden;
      box-shadow: 0 4px 20px rgba(0,0,0,0.08);
    }}
    .header {{
      background: linear-gradient(135deg,#1a1a2e 0%,#16213e 60%,#0f3460 100%);
      padding: 28px 40px; color: #fff;
    }}
    .header h1 {{ margin:0; font-size:20px; font-weight:700; }}
    .header p  {{ margin:6px 0 0; font-size:12px; opacity:.7; }}
    .body {{ padding:32px 40px; color:#2d3748; font-size:15px; line-height:1.75; }}
    .body p {{ margin:0 0 16px; }}
    .footer {{
      background:#f7fafc; border-top:1px solid #e2e8f0;
      padding:14px 40px; font-size:12px; color:#a0aec0; text-align:center;
    }}
  </style>
</head>
<body>
  <div class="wrapper">
    <div class="header">
      <h1>👋 Thanks for reaching out!</h1>
      <p>Auto-reply · Frandy Slueue — Software Engineer</p>
    </div>
    <div class="body">
{body_html}
    </div>
    <div class="footer">
      This is an automated reply. Expect a personal follow-up soon.
    </div>
  </div>
</body>
</html>"""
