from django.core.exceptions import ImproperlyConfigured


def validate(s: dict):
    errors = []
    if s["SECRET_KEY"] == "dev-only-change-me":
        errors.append("DJANGO_SECRET_KEY must be a real random value.")
    if "*" in s["ALLOWED_HOSTS"]:
        errors.append("ALLOWED_HOSTS must not contain *; set the real domain.")
    if s["TELEGRAM_ALLOW_IRANIAN"]:
        errors.append("TELEGRAM_ALLOW_IRANIAN is for testing only and must be off in production.")
    if not s["TELEGRAM_BOT_TOKEN"]:
        errors.append("TELEGRAM_BOT_TOKEN is not set.")
    if not s["TELEGRAM_WEBHOOK_SECRET"]:
        errors.append("TELEGRAM_WEBHOOK_SECRET is not set.")
    if s["SMS_BACKEND"].endswith("console_backend"):
        errors.append("SMS_BACKEND is still the console backend; configure a real provider.")
    if s["CELERY_TASK_ALWAYS_EAGER"]:
        errors.append("CELERY_EAGER must be 0 and a real worker (Celery + Redis) must run.")
    if errors:
        raise ImproperlyConfigured("Unsafe production settings:\n- " + "\n- ".join(errors))
