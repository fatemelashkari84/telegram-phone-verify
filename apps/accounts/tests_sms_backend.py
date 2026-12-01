from unittest import mock

import pytest
import requests

from apps.accounts import sms


def test_to_local_iran():
    assert sms.to_local_iran("+989121234567") == "09121234567"
    assert sms.to_local_iran("09121234567") == "09121234567"


def test_kavenegar_ok(settings):
    settings.KAVENEGAR_API_KEY, settings.KAVENEGAR_TEMPLATE = "KEY", "verify"
    resp = mock.Mock(); resp.json.return_value = {"return": {"status": 200}}
    with mock.patch("apps.accounts.sms.requests.get", return_value=resp) as g:
        sms.kavenegar_backend("+989121234567", "48213")
    args, kw = g.call_args
    assert args[0] == "https://api.kavenegar.com/v1/KEY/verify/lookup.json"
    assert kw["params"] == {"receptor": "09121234567", "token": "48213", "template": "verify"}


def test_kavenegar_api_error_raises(settings):
    settings.KAVENEGAR_API_KEY = "KEY"
    resp = mock.Mock(); resp.json.return_value = {"return": {"status": 418}}
    with mock.patch("apps.accounts.sms.requests.get", return_value=resp):
        with pytest.raises(sms.SmsSendError):
            sms.kavenegar_backend("09121234567", "1")


def test_network_error_does_not_leak_api_key(settings):
    settings.KAVENEGAR_API_KEY = "SECRETKEY"
    with mock.patch("apps.accounts.sms.requests.get", side_effect=requests.ConnectionError("https://x/SECRETKEY")):
        with pytest.raises(sms.SmsSendError) as e:
            sms.kavenegar_backend("09121234567", "1")
    assert "SECRETKEY" not in str(e.value) and e.value.__cause__ is None


def test_kavenegar_send_ok(settings):
    settings.KAVENEGAR_API_KEY, settings.KAVENEGAR_SENDER = "KEY", "2000660110"
    resp = mock.Mock(); resp.json.return_value = {"return": {"status": 200}}
    with mock.patch("apps.accounts.sms.requests.get", return_value=resp) as g:
        sms.kavenegar_send_backend("+989121234567", "48213")
    args, kw = g.call_args
    assert args[0] == "https://api.kavenegar.com/v1/KEY/sms/send.json"
    assert kw["params"]["sender"] == "2000660110"
    assert kw["params"]["receptor"] == "09121234567"
    assert "48213" in kw["params"]["message"]


def test_kavenegar_send_error_raises(settings):
    settings.KAVENEGAR_API_KEY, settings.KAVENEGAR_SENDER = "KEY", "1"
    resp = mock.Mock(); resp.json.return_value = {"return": {"status": 418}}
    with mock.patch("apps.accounts.sms.requests.get", return_value=resp):
        with pytest.raises(sms.SmsSendError):
            sms.kavenegar_send_backend("09121234567", "1")


def test_error_message_included_without_key(settings):
    settings.KAVENEGAR_API_KEY, settings.KAVENEGAR_SENDER = "SECRETKEY", "1"
    resp = mock.Mock(); resp.json.return_value = {"return": {"status": 418, "message": "insufficient credit"}}
    with mock.patch("apps.accounts.sms.requests.get", return_value=resp):
        with pytest.raises(sms.SmsSendError) as e:
            sms.kavenegar_send_backend("09121234567", "1")
    assert "418" in str(e.value) and "insufficient" in str(e.value) and "SECRETKEY" not in str(e.value)


def test_test_sms_command(settings):
    from django.core.management import call_command
    from django.core.management.base import CommandError
    settings.SMS_BACKEND = "apps.accounts.sms.console_backend"
    call_command("test_sms", "09121234567")
    settings.SMS_BACKEND = "apps.accounts.sms.kavenegar_send_backend"
    settings.KAVENEGAR_API_KEY = "K"
    with mock.patch("apps.accounts.sms.requests.get", side_effect=requests.ConnectionError("x")):
        with pytest.raises(CommandError):
            call_command("test_sms", "09121234567")
