from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts import telegram_api


class Command(BaseCommand):
    help = "Register the Telegram webhook: python manage.py set_telegram_webhook https://example.com"

    def add_arguments(self, parser):
        parser.add_argument("base_url")

    def handle(self, *args, base_url, **opts):
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError("TELEGRAM_BOT_TOKEN is not set.")
        if not settings.TELEGRAM_WEBHOOK_SECRET:
            raise CommandError("TELEGRAM_WEBHOOK_SECRET is not set.")
        url = base_url.rstrip("/") + "/api/v1/auth/telegram/webhook/"
        try:
            res = telegram_api.call(
                "setWebhook", url=url, secret_token=settings.TELEGRAM_WEBHOOK_SECRET,
                allowed_updates=["message"],
            )
        except telegram_api.TelegramAPIError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(str(res))
