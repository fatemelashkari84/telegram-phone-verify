from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .views import (
    MeView, PhoneVerifyConfirmView, RegisterView, SmsRequestView, SmsVerifyView,
    TelegramStartView, TelegramWebhookView,
)

urlpatterns = [
    path("register/", RegisterView.as_view()),
    path("login/", TokenObtainPairView.as_view()),
    path("token/refresh/", TokenRefreshView.as_view()),
    path("me/", MeView.as_view()),
    path("me/phone/sms-request/", SmsRequestView.as_view()),
    path("me/phone/sms-verify/", SmsVerifyView.as_view()),
    path("me/phone/telegram-start/", TelegramStartView.as_view()),
    path("telegram/webhook/", TelegramWebhookView.as_view()),
    path("me/phone/verify-confirm/", PhoneVerifyConfirmView.as_view()),
]
