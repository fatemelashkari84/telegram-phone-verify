import logging

import requests
from django.conf import settings
from django.utils.module_loading import import_string

from .phone_utils import normalize_phone

log = logging.getLogger(__name__)


def to_local_iran(phone: str) -> str:
    d = normalize_phone(phone)
    if d.startswith("98") and len(d) == 12:
        return "0" + d[2:]
    return d


def console_backend(phone: str, code: str):
    log.warning("SMS OTP to %s: %s", phone, code)


class SmsSendError(Exception):
    pass


def _check(data):
    ret = data.get("return", {})
    if ret.get("status") != 200:
        raise SmsSendError(f"Kavenegar error status={ret.get('status')} message={ret.get('message')}")


def kavenegar_backend(phone: str, code: str):
    url = f"https://api.kavenegar.com/v1/{settings.KAVENEGAR_API_KEY}/verify/lookup.json"
    params = {
        "receptor": to_local_iran(phone),
        "token": code,
        "template": settings.KAVENEGAR_TEMPLATE,
    }
    try:
        resp = requests.get(url, params=params, timeout=10)
        data = resp.json()
    except (requests.RequestException, ValueError):
        raise SmsSendError("Kavenegar request failed") from None
    _check(data)


def kavenegar_send_backend(phone: str, code: str):
    url = f"https://api.kavenegar.com/v1/{settings.KAVENEGAR_API_KEY}/sms/send.json"
    params = {
        "receptor": to_local_iran(phone),
        "sender": settings.KAVENEGAR_SENDER,
        "message": settings.OTP_SMS_TEXT.format(code=code),
    }
    try:
        resp = requests.get(url, params=params, timeout=10)
        data = resp.json()
    except (requests.RequestException, ValueError):
        raise SmsSendError("Kavenegar request failed") from None
    _check(data)


def send_otp_code(phone: str, code: str):
    import_string(settings.SMS_BACKEND)(phone, code)
