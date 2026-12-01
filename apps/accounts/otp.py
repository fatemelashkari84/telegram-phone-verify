import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from .models import OTPCode

OTP_TTL = timedelta(minutes=2)
MAX_ATTEMPTS = 5


class OTPError(APIException):
    status_code = 400
    default_code = "otp_invalid"
    default_detail = "The code is incorrect or has expired."


def _hash(target: str, code: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), f"{target}:{code}".encode(), hashlib.sha256
    ).hexdigest()


@transaction.atomic
def request_otp(*, target, channel, purpose=OTPCode.Purpose.VERIFY, recipient=None):
    OTPCode.objects.filter(target=target, purpose=purpose, used=False).update(used=True)
    code = f"{secrets.randbelow(10**5):05d}"
    OTPCode.objects.create(
        target=target, channel=channel, purpose=purpose,
        code_hash=_hash(target, code), expires_at=timezone.now() + OTP_TTL,
    )
    if channel == OTPCode.Channel.TELEGRAM:
        from .tasks import send_otp_telegram
        transaction.on_commit(lambda: send_otp_telegram.delay(recipient, code))
    elif channel == OTPCode.Channel.SMS:
        from .tasks import send_otp_sms
        transaction.on_commit(lambda: send_otp_sms.delay(recipient, code))
    return code if settings.DEBUG else None


@transaction.atomic
def verify_otp(*, target, code, purpose=OTPCode.Purpose.VERIFY):
    otp = (
        OTPCode.objects.select_for_update()
        .filter(target=target, purpose=purpose, used=False, expires_at__gt=timezone.now())
        .order_by("-created_at").first()
    )
    if not otp or otp.attempts >= MAX_ATTEMPTS:
        raise OTPError()
    otp.attempts += 1
    if not hmac.compare_digest(otp.code_hash, _hash(target, code)):
        otp.save(update_fields=["attempts"])
        raise OTPError()
    otp.used = True
    otp.save(update_fields=["used", "attempts"])
    return True
