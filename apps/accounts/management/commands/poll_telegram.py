import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts import telegram_api
from apps.accounts.views import TelegramWebhookView

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Local testing only: receives bot messages with getUpdates instead of a webhook "
        "(no public URL or ngrok needed). Any registered webhook is deleted."
    )

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Poll only once (for testing)")

    def handle(self, *args, once=False, **opts):
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError("TELEGRAM_BOT_TOKEN is not set.")
        try:
            telegram_api.call("deleteWebhook")
        except telegram_api.TelegramAPIError as exc:
            raise CommandError(str(exc)) from None
        handler = TelegramWebhookView()
        offset = None
        self.stdout.write("Polling... (press Ctrl+C to stop)")
        while True:
            try:
                payload = {"timeout": 30, "allowed_updates": ["message"]}
                if offset is not None:
                    payload["offset"] = offset
                res = telegram_api.call("getUpdates", http_timeout=40, **payload)
            except KeyboardInterrupt:
                break
            except Exception as exc:
                log.warning("getUpdates failed: %s", exc)
                if once:
                    raise
                time.sleep(3)
                continue
            for update in res.get("result", []):
                offset = update["update_id"] + 1
                try:
                    handler._handle(update)
                except Exception:
                    log.exception("update handling failed")
            if once:
                break
