import logging

import requests
from django.conf import settings

log = logging.getLogger(__name__)


class TelegramAPIError(Exception):
    pass


def call(method: str, *, http_timeout: int = 10, **payload):
    if not settings.TELEGRAM_BOT_TOKEN:
        log.warning("[TELEGRAM DEV] %s %s", method, payload)
        return {"ok": True, "dev": True}
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}"
    try:
        resp = requests.post(url, json=payload, timeout=http_timeout)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise TelegramAPIError(
            f"{method}: {type(exc).__name__} (cannot reach api.telegram.org; check your VPN or proxy)"
        ) from None
    if not data.get("ok"):
        raise TelegramAPIError(f"{method}: {data.get('error_code')} {data.get('description')}")
    return data


_username_cache = {}


def get_bot_username() -> str:
    token = settings.TELEGRAM_BOT_TOKEN
    if token:
        if _username_cache.get("token") == token:
            return _username_cache["username"]
        try:
            username = call("getMe")["result"]["username"]
        except Exception:
            username = ""
        if username:
            _username_cache.update(token=token, username=username)
            return username
    return settings.TELEGRAM_BOT_USERNAME
