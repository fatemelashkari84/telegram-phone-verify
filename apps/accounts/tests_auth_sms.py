from unittest import mock

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

B = "/api/v1/auth/"


@pytest.fixture(autouse=True)
def _c():
    cache.clear()


@pytest.mark.django_db
def test_register_login_me_flow():
    c = APIClient()
    r = c.post(B + "register/", {"email": "A@x.com", "password": "S3cure-pass!", "phone": "+4915112345678"}, format="json")
    assert r.status_code == 201 and r.data["data"]["phone_verified"] is False
    assert c.post(B + "register/", {"email": "a@x.com", "password": "S3cure-pass!"}, format="json").status_code == 400
    tok = c.post(B + "login/", {"username": "a@x.com", "password": "S3cure-pass!"}, format="json").data["access"]
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")
    assert c.get(B + "me/").data["data"]["email"] == "a@x.com"


@pytest.mark.django_db
def test_weak_password_rejected():
    r = APIClient().post(B + "register/", {"email": "b@x.com", "password": "12345678"}, format="json")
    assert r.status_code == 400


@pytest.mark.django_db
def test_changing_phone_resets_verified():
    from django.contrib.auth import get_user_model
    u = get_user_model().objects.create_user(username="c", password="x", phone="+4915112345678", phone_verified=True)
    c = APIClient(); c.force_authenticate(u)
    c.patch(B + "me/", {"phone": "+4915100000000"}, format="json")
    u.refresh_from_db(); assert not u.phone_verified


@pytest.mark.django_db
def test_sms_flow_iranian(django_capture_on_commit_callbacks):
    from django.contrib.auth import get_user_model
    u = get_user_model().objects.create_user(username="d", password="x", phone="09121234567")
    c = APIClient(); c.force_authenticate(u)
    with mock.patch("apps.accounts.tasks.send_otp_sms") as t, django_capture_on_commit_callbacks(execute=True):
        assert c.post(B + "me/phone/sms-request/").status_code == 200
    phone, code = t.delay.call_args[0]
    assert phone == "989121234567"
    assert c.post(B + "me/phone/sms-verify/", {"code": code}, format="json").status_code == 200
    u.refresh_from_db(); assert u.phone_verified


@pytest.mark.django_db
def test_sms_rejected_for_foreign_number():
    from django.contrib.auth import get_user_model
    u = get_user_model().objects.create_user(username="e", password="x", phone="+4915112345678")
    c = APIClient(); c.force_authenticate(u)
    assert c.post(B + "me/phone/sms-request/").status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize("phone,ok", [
    ("09121234567", True), ("+989121234567", True), ("989121234567", True),
    ("۰۹۱۲۱۲۳۴۵۶۷", True), ("+4915112345678", True), ("004915112345678", True),
    ("9121234567", False), ("4915112345678", False), ("12345", False),
])
def test_phone_format_validation(phone, ok):
    r = APIClient().post(B + "register/", {"email": f"{abs(hash(phone))}@x.com", "password": "S3cure-pass!", "phone": phone}, format="json")
    assert (r.status_code == 201) == ok


@pytest.mark.django_db
def test_persian_digits_detected_as_iranian():
    from apps.accounts.phone_utils import is_iranian, normalize_phone
    assert is_iranian("۰۹۱۲۱۲۳۴۵۶۷") and normalize_phone("۰۹۱۲۱۲۳۴۵۶۷") == "989121234567"


@pytest.mark.django_db
def test_patch_me_rejects_ambiguous_phone():
    from django.contrib.auth import get_user_model
    u = get_user_model().objects.create_user(username="p", password="x", phone="+4915112345678")
    c = APIClient(); c.force_authenticate(u)
    assert c.patch(B + "me/", {"phone": "9121234567"}, format="json").status_code == 400
