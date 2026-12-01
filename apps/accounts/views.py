import hmac
import json
import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AuditLog, OTPCode, TelegramLink, TELEGRAM_LINK_TTL
from . import telegram_api
from .otp import request_otp, verify_otp
from .phone_utils import is_iranian, is_valid_phone_input, normalize_phone, otp_target
from .tasks import send_telegram_message
from .throttles import OtpRequestThrottle, OtpVerifyThrottle, RegisterThrottle

log = logging.getLogger(__name__)

SHARE_KEYBOARD = {
    "keyboard": [[{"text": "Share phone number", "request_contact": True}]],
    "resize_keyboard": True,
    "one_time_keyboard": True,
}
REMOVE_KEYBOARD = {"remove_keyboard": True}


def _err(msg, code=400):
    return Response({"success": False, "error": msg}, status=code)


def _client_ip(request):
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    return xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")


def _check_eligible(user):
    if not user.phone:
        return "No phone number is registered for this account."
    if user.phone_verified:
        return "Your phone number is already verified."
    if is_iranian(user.phone) and not settings.TELEGRAM_ALLOW_IRANIAN:
        return "Iranian numbers are verified by SMS."
    return None


class TelegramStartView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [OtpRequestThrottle]

    @transaction.atomic
    def post(self, request):
        user = request.user
        problem = _check_eligible(user)
        if problem:
            return _err(problem)
        username = telegram_api.get_bot_username()
        if not username:
            return _err("The Telegram bot username is not configured.", 503)
        TelegramLink.objects.filter(user=user, used=False).update(used=True)
        link = TelegramLink.objects.create(user=user)
        return Response({
            "bot_url": f"https://t.me/{username}?start={link.token}",
            "expires_in": TELEGRAM_LINK_TTL,
        })


class TelegramWebhookView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def post(self, request):
        got = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not settings.TELEGRAM_WEBHOOK_SECRET or not hmac.compare_digest(
            got, settings.TELEGRAM_WEBHOOK_SECRET
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            self._handle(request.data)
        except Exception:
            log.exception("telegram webhook failed")
        return Response(status=status.HTTP_200_OK)

    def _handle(self, update):
        msg = update.get("message") if isinstance(update, dict) else None
        if not msg or msg.get("chat", {}).get("type") != "private":
            return
        chat_id = msg["chat"]["id"]
        text = msg.get("text") or ""
        if text.startswith("/start"):
            parts = text.split(maxsplit=1)
            self._on_start(chat_id, parts[1].strip() if len(parts) > 1 else "")
        elif msg.get("contact"):
            self._on_contact(chat_id, msg)

    @transaction.atomic
    def _on_start(self, chat_id, token):
        link = (
            TelegramLink.objects.select_for_update().select_related("user")
            .filter(token=token).first() if token else None
        )
        if not link or not link.is_valid():
            send_telegram_message.delay(
                chat_id, "This link is invalid or has expired. Please start again from the website.")
            return
        link.chat_id = chat_id
        link.save(update_fields=["chat_id"])
        send_telegram_message.delay(
            chat_id, "To verify your number, tap the Share phone number button.", SHARE_KEYBOARD)

    @transaction.atomic
    def _on_contact(self, chat_id, msg):
        link = (
            TelegramLink.objects.select_for_update().select_related("user")
            .filter(chat_id=chat_id, used=False, expires_at__gt=timezone.now())
            .order_by("-created_at").first()
        )
        if not link:
            send_telegram_message.delay(
                chat_id, "No active request. Please start again from the website.", REMOVE_KEYBOARD)
            return
        contact = msg["contact"]
        user = link.user
        link.used = True
        link.save(update_fields=["used"])

        own = contact.get("user_id") == msg.get("from", {}).get("id")
        same = normalize_phone(contact.get("phone_number")) == normalize_phone(user.phone)
        if not (own and same):
            send_telegram_message.delay(
                chat_id,
                "The phone number of your Telegram account does not match the number on your account, or it is not your own number.",
                REMOVE_KEYBOARD)
            return
        request_otp(
            target=otp_target(user), channel=OTPCode.Channel.TELEGRAM,
            purpose=OTPCode.Purpose.VERIFY, recipient=chat_id,
        )


class VerifyConfirmSerializer(serializers.Serializer):
    code = serializers.RegexField(r"^\d{5}$", max_length=5)


class PhoneVerifyConfirmView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [OtpVerifyThrottle]

    @transaction.atomic
    def post(self, request):
        user = request.user
        problem = _check_eligible(user)
        if problem:
            return _err(problem)
        ser = VerifyConfirmSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        verify_otp(target=otp_target(user), code=ser.validated_data["code"])
        user.phone_verified = True
        user.save(update_fields=["phone_verified"])
        AuditLog.objects.create(
            user=user, action="phone_verified_telegram", ip=_client_ip(request),
            metadata={"phone": normalize_phone(user.phone), "channel": "telegram"},
        )
        return Response({"success": True, "data": {"phone_verified": True}})


User = get_user_model()

PHONE_FORMAT_HELP = (
    "Enter an Iranian number as 09xxxxxxxxx, or any other number in international format "
    "starting with + (for example +4915112345678)."
)


def _user_data(u):
    return {"id": u.id, "email": u.email, "phone": u.phone, "phone_verified": u.phone_verified}


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=20)

    def validate_email(self, v):
        v = v.lower()
        if User.objects.filter(username__iexact=v).exists():
            raise serializers.ValidationError("This email is already registered.")
        return v

    def validate_password(self, v):
        validate_password(v)
        return v

    def validate_phone(self, v):
        if v and not is_valid_phone_input(v):
            raise serializers.ValidationError(PHONE_FORMAT_HELP)
        return v


class RegisterView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [RegisterThrottle]

    def post(self, request):
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        user = User.objects.create_user(
            username=d["email"], email=d["email"], password=d["password"],
            phone=d.get("phone", ""),
        )
        return Response({"success": True, "data": _user_data(user)}, status=201)


class MeSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20, allow_blank=True)

    def validate_phone(self, v):
        if v and not is_valid_phone_input(v):
            raise serializers.ValidationError(PHONE_FORMAT_HELP)
        return v


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"success": True, "data": _user_data(request.user)})

    def patch(self, request):
        ser = MeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = request.user
        new = ser.validated_data["phone"]
        if normalize_phone(new) != normalize_phone(user.phone):
            user.phone = new
            user.phone_verified = False
            user.save(update_fields=["phone", "phone_verified"])
        return Response({"success": True, "data": _user_data(user)})


def _sms_target(user):
    return f"u{user.id}:sms:{normalize_phone(user.phone)}"


def _check_sms_eligible(user):
    if not user.phone:
        return "No phone number is registered for this account."
    if user.phone_verified:
        return "Your phone number is already verified."
    if not is_iranian(user.phone):
        return "Foreign numbers are verified through Telegram."
    return None


class SmsRequestView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [OtpRequestThrottle]

    def post(self, request):
        user = request.user
        problem = _check_sms_eligible(user)
        if problem:
            return _err(problem)
        request_otp(target=_sms_target(user), channel=OTPCode.Channel.SMS,
                    purpose=OTPCode.Purpose.VERIFY, recipient=normalize_phone(user.phone))
        return Response({"success": True, "data": {"expires_in": 120}})


class SmsVerifyView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [OtpVerifyThrottle]

    @transaction.atomic
    def post(self, request):
        user = request.user
        problem = _check_sms_eligible(user)
        if problem:
            return _err(problem)
        ser = VerifyConfirmSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        verify_otp(target=_sms_target(user), code=ser.validated_data["code"])
        user.phone_verified = True
        user.save(update_fields=["phone_verified"])
        AuditLog.objects.create(user=user, action="phone_verified_sms", ip=_client_ip(request),
                                metadata={"phone": normalize_phone(user.phone), "channel": "sms"})
        return Response({"success": True, "data": {"phone_verified": True}})
