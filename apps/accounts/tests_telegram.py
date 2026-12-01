from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, OTPCode, TelegramLink

SECRET = "test-secret"
HDR = {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": SECRET}
START = "/api/v1/auth/me/phone/telegram-start/"
WEBHOOK = "/api/v1/auth/telegram/webhook/"
CONFIRM = "/api/v1/auth/me/phone/verify-confirm/"
CHAT, TG_USER = 555, 777


def make_user(phone="+4915112345678", verified=False):
    U = get_user_model()
    return U.objects.create_user(username=f"u{U.objects.count()}", password="x",
                                 phone=phone, phone_verified=verified)


@pytest.fixture(autouse=True)
def _env(settings):
    settings.TELEGRAM_WEBHOOK_SECRET = SECRET
    settings.TELEGRAM_BOT_USERNAME = "TimeCoachBot"
    cache.clear()


@pytest.fixture
def tg():
    with mock.patch("apps.accounts.views.send_telegram_message") as msg, \
         mock.patch("apps.accounts.tasks.send_otp_telegram") as otp:
        yield msg, otp


def auth(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def hook(payload, secret=True):
    return APIClient().post(WEBHOOK, payload, format="json", **(HDR if secret else {}))


def start_msg(token):
    return {"message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": TG_USER},
                        "text": f"/start {token}"}}


def contact_msg(phone, contact_uid=TG_USER):
    return {"message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": TG_USER},
                        "contact": {"phone_number": phone, "user_id": contact_uid}}}


@pytest.mark.django_db
def test_start_ok():
    r = auth(make_user()).post(START)
    assert r.status_code == 200
    assert r.data["expires_in"] == 600
    assert r.data["bot_url"].startswith("https://t.me/TimeCoachBot?start=")


@pytest.mark.django_db
@pytest.mark.parametrize("phone,verified", [("09121234567", False), ("+989121234567", False),
                                            ("+4915112345678", True)])
def test_start_rejects_iranian_or_verified(phone, verified):
    assert auth(make_user(phone, verified)).post(START).status_code == 400


@pytest.mark.django_db
def test_new_link_invalidates_old():
    c = auth(make_user())
    c.post(START); c.post(START)
    assert TelegramLink.objects.filter(used=False).count() == 1


@pytest.mark.django_db
def test_start_requires_auth():
    assert APIClient().post(START).status_code in (401, 403)


@pytest.mark.django_db
def test_webhook_wrong_secret():
    assert hook({}, secret=False).status_code == 403


@pytest.mark.django_db
def test_start_message_saves_chat_id_and_asks_contact(tg):
    msg, _ = tg
    link = TelegramLink.objects.create(user=make_user())
    assert hook(start_msg(link.token)).status_code == 200
    link.refresh_from_db()
    assert link.chat_id == CHAT
    assert "request_contact" in str(msg.delay.call_args)


@pytest.mark.django_db
def test_expired_token_rejected(tg):
    link = TelegramLink.objects.create(user=make_user(),
                                       expires_at=timezone.now() - timedelta(seconds=1))
    hook(start_msg(link.token))
    link.refresh_from_db()
    assert link.chat_id is None


@pytest.mark.django_db
def test_contact_foreign_user_id_rejected(tg, django_capture_on_commit_callbacks):
    _, otp = tg
    link = TelegramLink.objects.create(user=make_user(), chat_id=CHAT)
    with django_capture_on_commit_callbacks(execute=True):
        hook(contact_msg("+4915112345678", contact_uid=999))
    otp.delay.assert_not_called()
    link.refresh_from_db()
    assert link.used


@pytest.mark.django_db
def test_contact_phone_mismatch_rejected(tg, django_capture_on_commit_callbacks):
    _, otp = tg
    TelegramLink.objects.create(user=make_user(), chat_id=CHAT)
    with django_capture_on_commit_callbacks(execute=True):
        hook(contact_msg("+4915199999999"))
    otp.delay.assert_not_called()


@pytest.mark.django_db
def test_contact_sends_otp_with_chat_id(tg, django_capture_on_commit_callbacks):
    _, otp = tg
    TelegramLink.objects.create(user=make_user(), chat_id=CHAT)
    with django_capture_on_commit_callbacks(execute=True):
        hook(contact_msg("4915112345678"))
    chat_id, code = otp.delay.call_args[0]
    assert chat_id == CHAT and len(code) == 5
    assert OTPCode.objects.get().channel == "tg"


@pytest.mark.django_db
def test_full_flow_and_wrong_code(tg, django_capture_on_commit_callbacks):
    _, otp = tg
    user = make_user()
    c = auth(user)
    token = c.post(START).data["bot_url"].split("start=")[1]
    hook(start_msg(token))
    with django_capture_on_commit_callbacks(execute=True):
        hook(contact_msg("+4915112345678"))
    _, code = otp.delay.call_args[0]

    wrong = "00000" if code != "00000" else "11111"
    assert c.post(CONFIRM, {"code": wrong}, format="json").status_code == 400
    user.refresh_from_db(); assert not user.phone_verified

    r = c.post(CONFIRM, {"code": code}, format="json")
    assert r.status_code == 200 and r.data["success"] is True
    user.refresh_from_db(); assert user.phone_verified
    assert AuditLog.objects.filter(user=user, action="phone_verified_telegram").exists()


@pytest.mark.django_db
def test_code_cannot_be_reused(tg, django_capture_on_commit_callbacks):
    _, otp = tg
    user = make_user()
    TelegramLink.objects.create(user=user, chat_id=CHAT)
    with django_capture_on_commit_callbacks(execute=True):
        hook(contact_msg("+4915112345678"))
    _, code = otp.delay.call_args[0]
    c = auth(user)
    assert c.post(CONFIRM, {"code": code}, format="json").status_code == 200
    user.refresh_from_db(); user.phone_verified = False; user.save()
    assert c.post(CONFIRM, {"code": code}, format="json").status_code == 400


@pytest.mark.django_db
def test_iranian_allowed_with_flag_and_matches_telegram_format(settings, tg, django_capture_on_commit_callbacks):
    _, otp = tg
    settings.TELEGRAM_ALLOW_IRANIAN = True
    user = make_user("09121234567")
    c = auth(user)
    assert c.post(START).status_code == 200
    TelegramLink.objects.filter(user=user).update(chat_id=CHAT)
    with django_capture_on_commit_callbacks(execute=True):
        hook(contact_msg("989121234567"))
    _, code = otp.delay.call_args[0]
    assert c.post(CONFIRM, {"code": code}, format="json").status_code == 200


@pytest.mark.django_db
def test_iranian_rejected_without_flag(settings):
    settings.TELEGRAM_ALLOW_IRANIAN = False
    assert auth(make_user("09121234567")).post(START).status_code == 400


@pytest.mark.django_db
def test_poll_command_processes_start_update(tg, settings):
    from django.core.management import call_command
    settings.TELEGRAM_BOT_TOKEN = "123:fake"
    msg, _ = tg
    link = TelegramLink.objects.create(user=make_user())

    def fake_call(method, **kw):
        if method == "getUpdates":
            return {"ok": True, "result": [{"update_id": 10, **start_msg(link.token)}]}
        return {"ok": True}

    with mock.patch("apps.accounts.telegram_api.call", side_effect=fake_call) as c:
        call_command("poll_telegram", "--once")
    assert [x.args[0] for x in c.call_args_list] == ["deleteWebhook", "getUpdates"]
    link.refresh_from_db()
    assert link.chat_id == CHAT
    assert "request_contact" in str(msg.delay.call_args)


def test_telegram_api_error_does_not_leak_token(settings):
    import requests
    from apps.accounts import telegram_api
    settings.TELEGRAM_BOT_TOKEN = "123:SECRET"
    with mock.patch("apps.accounts.telegram_api.requests.post",
                    side_effect=requests.ConnectionError("https://api.telegram.org/bot123:SECRET/x")):
        with pytest.raises(telegram_api.TelegramAPIError) as e:
            telegram_api.call("getMe")
    assert "SECRET" not in str(e.value) and e.value.__cause__ is None


@pytest.mark.django_db
def test_poll_unreachable_telegram_gives_clean_error(settings):
    from django.core.management import call_command
    from django.core.management.base import CommandError
    from apps.accounts import telegram_api
    settings.TELEGRAM_BOT_TOKEN = "123:SECRET"
    with mock.patch("apps.accounts.telegram_api.requests.post", side_effect=__import__("requests").ConnectionError("x")):
        with pytest.raises(CommandError) as e:
            call_command("poll_telegram", "--once")
    assert "SECRET" not in str(e.value)


def test_set_webhook_requires_token_and_secret(settings):
    from django.core.management import call_command
    from django.core.management.base import CommandError
    settings.TELEGRAM_BOT_TOKEN = ""
    settings.TELEGRAM_WEBHOOK_SECRET = "s"
    with pytest.raises(CommandError):
        call_command("set_telegram_webhook", "https://example.com")
    settings.TELEGRAM_BOT_TOKEN = "1:x"
    settings.TELEGRAM_WEBHOOK_SECRET = ""
    with pytest.raises(CommandError):
        call_command("set_telegram_webhook", "https://example.com")


def test_set_webhook_sends_secret_and_url(settings):
    from django.core.management import call_command
    settings.TELEGRAM_BOT_TOKEN = "1:x"
    settings.TELEGRAM_WEBHOOK_SECRET = "sec"
    with mock.patch("apps.accounts.telegram_api.call", return_value={"ok": True}) as c:
        call_command("set_telegram_webhook", "https://example.com/")
    assert c.call_args.args[0] == "setWebhook"
    assert c.call_args.kwargs["url"] == "https://example.com/api/v1/auth/telegram/webhook/"
    assert c.call_args.kwargs["secret_token"] == "sec"


@pytest.mark.django_db
def test_bot_username_is_taken_from_telegram_when_token_set(settings):
    from apps.accounts import telegram_api
    telegram_api._username_cache.clear()
    settings.TELEGRAM_BOT_TOKEN = "1:abc"
    settings.TELEGRAM_BOT_USERNAME = "WrongName"
    with mock.patch("apps.accounts.telegram_api.requests.post") as post:
        post.return_value.json.return_value = {"ok": True, "result": {"username": "RealBot"}}
        r = auth(make_user()).post(START)
    assert r.data["bot_url"].startswith("https://t.me/RealBot?start=")
    telegram_api._username_cache.clear()


@pytest.mark.django_db
def test_bot_username_falls_back_to_setting_when_telegram_unreachable(settings):
    import requests
    from apps.accounts import telegram_api
    telegram_api._username_cache.clear()
    settings.TELEGRAM_BOT_TOKEN = "1:abc"
    settings.TELEGRAM_BOT_USERNAME = "ConfiguredBot"
    with mock.patch("apps.accounts.telegram_api.requests.post", side_effect=requests.ConnectionError("x")):
        r = auth(make_user()).post(START)
    assert r.data["bot_url"].startswith("https://t.me/ConfiguredBot?start=")
    telegram_api._username_cache.clear()


@pytest.mark.django_db
def test_start_fails_clearly_without_any_username(settings):
    settings.TELEGRAM_BOT_TOKEN = ""
    settings.TELEGRAM_BOT_USERNAME = ""
    r = auth(make_user()).post(START)
    assert r.status_code == 503 and "not configured" in r.data["error"]
