from flask import Flask
from threading import Thread
import hashlib
import os
import re

import requests

# python-telegram-bot embeds the rejected token in InvalidToken's exception
# message. Replace the message at construction time so no traceback can leak it.
try:
    from telegram.error import InvalidToken

    _SAFE_INVALID_TOKEN_MESSAGE = (
        "Telegram rejected TELEGRAM_BOT_TOKEN (secret value redacted)."
    )

    def _redacted_invalid_token_init(self, *args, **kwargs):
        Exception.__init__(self, _SAFE_INVALID_TOKEN_MESSAGE)

    def _redacted_invalid_token_message(self):
        return _SAFE_INVALID_TOKEN_MESSAGE

    InvalidToken.__init__ = _redacted_invalid_token_init
    InvalidToken.__str__ = _redacted_invalid_token_message
    InvalidToken.__repr__ = _redacted_invalid_token_message
except Exception:
    # Keep module import resilient; main.py will report missing dependencies.
    print("[startup] WARNING: Could not install InvalidToken log redaction.")

# main.py imports keep_alive from this module before it reads the token.
_TOKEN_KEY = "TELEGRAM_BOT_TOKEN"
_raw_token = os.environ.get(_TOKEN_KEY, "")
_token = _raw_token.strip()

if _token != _raw_token:
    os.environ[_TOKEN_KEY] = _token
    print("[startup] Removed leading/trailing whitespace from TELEGRAM_BOT_TOKEN.")

# A short one-way fingerprint allows comparison with the exact token copied
# from BotFather without revealing the token itself.
_TOKEN_FINGERPRINT = (
    hashlib.sha256(_token.encode("utf-8")).hexdigest()[:12] if _token else None
)

if not _token:
    print("[startup] ERROR: TELEGRAM_BOT_TOKEN is missing or empty.")
elif not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", _token):
    print("[startup] WARNING: TELEGRAM_BOT_TOKEN is present but does not match the expected BotFather token format. Value hidden.")
else:
    print(
        "[startup] TELEGRAM_BOT_TOKEN is present and format-valid. "
        f"Fingerprint={_TOKEN_FINGERPRINT}; length={len(_token)}. Value hidden."
    )

app = Flask('')


@app.route('/')
def home():
    return "Bot web service is running.", 200


def _telegram_auth_check():
    """Check the configured token against Telegram without exposing it."""
    token = os.environ.get(_TOKEN_KEY, "").strip()
    fingerprint = (
        hashlib.sha256(token.encode("utf-8")).hexdigest()[:12] if token else None
    )
    if not token:
        return {
            "status": "error",
            "telegram": "token_missing",
            "token_fingerprint": None,
        }, 503

    try:
        response = requests.get(
            f"https://api.telegram.org/bot{token}/getMe",
            timeout=(3, 5),
        )
        payload = response.json()
    except (requests.RequestException, ValueError):
        # Do not log request exceptions: they can contain the token URL.
        return {
            "status": "error",
            "telegram": "unreachable",
            "token_fingerprint": fingerprint,
        }, 503

    if response.ok and payload.get("ok") is True:
        return {
            "status": "ok",
            "telegram": "authenticated",
            "token_fingerprint": fingerprint,
            "bot_username": payload.get("result", {}).get("username"),
        }, 200

    if response.status_code == 401:
        return {
            "status": "error",
            "telegram": "unauthorized",
            "token_fingerprint": fingerprint,
        }, 503

    return {
        "status": "error",
        "telegram": "api_error",
        "token_fingerprint": fingerprint,
        "telegram_http_status": response.status_code,
    }, 503


@app.route('/health')
@app.route('/healthz')
def health():
    return _telegram_auth_check()


def run():
    port = int(os.environ.get('PORT', os.environ.get('BOT_KEEPALIVE_PORT', 6000)))
    app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)


def keep_alive():
    t = Thread(target=run, daemon=True)
    t.start()
