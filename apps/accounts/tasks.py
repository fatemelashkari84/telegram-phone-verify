import logging

from celery import shared_task

from . import telegram_api
from .sms import send_otp_code

log = logging.getLogger(__name__)


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def send_otp_telegram(self, chat_id, code):
    telegram_api.call(
        "sendMessage",
        chat_id=chat_id,
        text=f"TimeCoach Academy verification code: {code}",
        reply_markup={"remove_keyboard": True},
    )


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def send_telegram_message(self, chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    telegram_api.call("sendMessage", **payload)


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def send_otp_sms(self, phone, code):
    try:
        send_otp_code(phone, code)
    except Exception as exc:
        log.error("send_otp_sms failed: %s", exc)
        raise
