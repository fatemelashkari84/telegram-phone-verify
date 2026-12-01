import secrets

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.sms import send_otp_code


class Command(BaseCommand):
    help = "Send a test SMS directly (no API or Celery): python manage.py test_sms 09121234567"

    def add_arguments(self, parser):
        parser.add_argument("phone")

    def handle(self, *args, phone, **opts):
        code = f"{secrets.randbelow(10**5):05d}"
        try:
            send_otp_code(phone, code)
        except Exception as exc:
            raise CommandError(f"Sending failed: {exc}") from None
        self.stdout.write(self.style.SUCCESS(f"Sent (code: {code}). Check your phone."))
