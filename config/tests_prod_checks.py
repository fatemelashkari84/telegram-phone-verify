import pytest
from django.core.exceptions import ImproperlyConfigured

from config.prod_checks import validate

GOOD = dict(
    SECRET_KEY="a-real-random-key", ALLOWED_HOSTS=["example.com"], TELEGRAM_ALLOW_IRANIAN=False,
    TELEGRAM_BOT_TOKEN="1:x", TELEGRAM_WEBHOOK_SECRET="s",
    SMS_BACKEND="apps.accounts.sms.kavenegar_send_backend", CELERY_TASK_ALWAYS_EAGER=False,
)


def test_good_settings_pass():
    validate(GOOD)


@pytest.mark.parametrize("key,bad", [
    ("SECRET_KEY", "dev-only-change-me"), ("ALLOWED_HOSTS", ["*"]), ("TELEGRAM_ALLOW_IRANIAN", True),
    ("TELEGRAM_BOT_TOKEN", ""), ("TELEGRAM_WEBHOOK_SECRET", ""),
    ("SMS_BACKEND", "apps.accounts.sms.console_backend"), ("CELERY_TASK_ALWAYS_EAGER", True),
])
def test_each_unsafe_setting_rejected(key, bad):
    with pytest.raises(ImproperlyConfigured):
        validate({**GOOD, key: bad})
