# Phone verification for foreign numbers via a Telegram bot

SMS only reaches Iranian numbers (`09...`). Users with a foreign phone number can register with an email address, but their `phone_verified` flag would stay `False` forever.

This project lets those users verify their number **for free through a Telegram bot**:

1. The user asks the website for a verification link.
2. The user opens the link, presses **Start** in the bot and shares their phone number with the **Share phone number** button.
3. The backend checks that the shared contact belongs to the user and matches the phone number on the account.
4. The bot sends a 5-digit code in the chat. The user types it into the website and `phone_verified` becomes `True`.

Iranian numbers keep using SMS (Kavenegar is implemented as the provider).

The project is a self-contained Django + Django REST Framework + Celery application. Because it was built from scratch it also contains minimal registration, login and profile endpoints, which you can replace with your existing ones when integrating (see [Integrating into an existing project](#integrating-into-an-existing-project)).

## Contents

- [How it works](#how-it-works)
- [API reference](#api-reference)
- [Quick start (no external services)](#quick-start-no-external-services)
- [Testing with a real Telegram bot](#testing-with-a-real-telegram-bot)
- [Configuration](#configuration)
- [Management commands](#management-commands)
- [SMS providers](#sms-providers)
- [Running the tests](#running-the-tests)
- [Production checklist](#production-checklist)
- [Design decisions and security notes](#design-decisions-and-security-notes)
- [Project layout](#project-layout)
- [Integrating into an existing project](#integrating-into-an-existing-project)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)

## How it works

```mermaid
sequenceDiagram
    participant F as Frontend
    participant B as Backend
    participant T as Telegram
    participant C as Celery worker

    F->>B: POST /me/phone/telegram-start/ (JWT)
    B-->>F: {bot_url, expires_in: 600}
    F->>T: user opens bot_url and presses Start
    T->>B: POST /telegram/webhook/ ("/start <token>")
    B->>B: validate token, store chat_id
    B->>C: send "Share phone number" keyboard
    C->>T: sendMessage (request_contact button)
    T->>B: POST /telegram/webhook/ (contact)
    B->>B: contact.user_id == from.id and phone matches?
    B->>C: send_otp_telegram(chat_id, code)
    C->>T: sendMessage (code, remove_keyboard)
    F->>B: POST /me/phone/verify-confirm/ {code}
    B-->>F: {"success": true, ...} and phone_verified = true
```

Key points:

- Every `TelegramLink` token is random (`secrets.token_urlsafe`), single-use and valid for **10 minutes**. Requesting a new link invalidates the user's previous links.
- The webhook is authenticated with the `X-Telegram-Bot-Api-Secret-Token` header and always answers `200` after that check, so Telegram does not retry.
- If the shared contact does not match the account (not the user's own contact, or a different number), the bot answers with an error message instead of a code and the link is burned.
- The code is a 5-digit number, valid for **2 minutes**, at most **5 attempts**, stored only as an HMAC hash.

## API reference

All endpoints live under `/api/v1/auth/`. Endpoints marked "JWT" need the header `Authorization: Bearer <access token>`.

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `register/` | none | Create an account |
| POST | `login/` | none | Get `access` and `refresh` tokens (`username` is the email) |
| POST | `token/refresh/` | none | Refresh the access token |
| GET / PATCH | `me/` | JWT | Read the profile / change the phone number (changing it resets `phone_verified`) |
| POST | `me/phone/telegram-start/` | JWT | Start Telegram verification (foreign numbers) |
| POST | `telegram/webhook/` | secret header | Receives Telegram updates |
| POST | `me/phone/verify-confirm/` | JWT | Confirm the Telegram code |
| POST | `me/phone/sms-request/` | JWT | Send an SMS code (Iranian numbers) |
| POST | `me/phone/sms-verify/` | JWT | Confirm the SMS code |

### Phone number format

- Iranian numbers: `09xxxxxxxxx`, or `+98...` / `98...`.
- Any other country: international format with a leading `+` or `00`, for example `+4915112345678`.
- Persian and Arabic digits are converted automatically.
- Ambiguous input such as `9121234567` is rejected, because it could belong to any country.

### `POST register/`

```json
{ "email": "user@example.com", "password": "S3cure-pass!", "phone": "+4915112345678" }
```
`201`:
```json
{ "success": true, "data": { "id": 1, "email": "user@example.com", "phone": "+4915112345678", "phone_verified": false } }
```

### `POST me/phone/telegram-start/`

`200`:
```json
{ "bot_url": "https://t.me/YourBot?start=Xk9p...", "expires_in": 600 }
```
`400` (`{"success": false, "error": "..."}`) when:
- the account has no phone number,
- the phone is already verified,
- the phone is Iranian (`Iranian numbers are verified by SMS.`).

`503` if the bot username cannot be determined. `429` when throttled.

### `POST telegram/webhook/`

Called by Telegram, not by the frontend. `403` if the secret header is missing or wrong, otherwise always `200` with an empty body.

### `POST me/phone/verify-confirm/`

```json
{ "code": "48213" }
```
`200`:
```json
{ "success": true, "data": { "phone_verified": true } }
```
`400` with `{"detail": "The code is incorrect or has expired."}` for a wrong or expired code. An audit record (`phone_verified_telegram`) is written on success.

### Throttling

| Scope | Applies to | Limit |
|---|---|---|
| `otp_request` | `telegram-start`, `sms-request` | 5 per hour per user |
| `otp_verify` | `verify-confirm`, `sms-verify` | 10 per hour per user |
| `register` | `register` | 20 per hour per IP |

## Quick start (no external services)

This mode needs no Redis, no SMS provider and no Telegram bot. Celery tasks run immediately inside the request and messages are printed to the server console.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
pytest                             # optional: run the test suite
python manage.py runserver
```

Try the SMS flow (Iranian number); the code is printed in the server console:

```bash
B=http://localhost:8000/api/v1/auth
J="Content-Type: application/json"

curl -s -X POST $B/register/ -H "$J" -d '{"email":"a@test.com","password":"S3cure-pass!","phone":"09121234567"}'
TOK=$(curl -s -X POST $B/login/ -H "$J" -d '{"username":"a@test.com","password":"S3cure-pass!"}' | sed 's/.*"access":"\([^"]*\)".*/\1/')
curl -s -X POST $B/me/phone/sms-request/ -H "Authorization: Bearer $TOK"
curl -s -X POST $B/me/phone/sms-verify/ -H "Authorization: Bearer $TOK" -H "$J" -d '{"code":"<code from the server console>"}'
curl -s $B/me/ -H "Authorization: Bearer $TOK"
```

You can also simulate the whole Telegram flow without a bot by posting fake updates to the webhook:

```bash
export TELEGRAM_WEBHOOK_SECRET=devsecret      # set before starting the server
H="X-Telegram-Bot-Api-Secret-Token: devsecret"

# 1. register a foreign-number user, log in and call telegram-start to get <token>
# 2. simulate "Start"
curl -s -X POST $B/telegram/webhook/ -H "$J" -H "$H" \
  -d '{"message":{"chat":{"id":555,"type":"private"},"from":{"id":777},"text":"/start <token>"}}'
# 3. simulate "Share phone number"
curl -s -X POST $B/telegram/webhook/ -H "$J" -H "$H" \
  -d '{"message":{"chat":{"id":555,"type":"private"},"from":{"id":777},"contact":{"phone_number":"4915112345678","user_id":777}}}'
# 4. read the code from the server console and call verify-confirm
```

## Testing with a real Telegram bot

Create a bot with `@BotFather` (`/newbot`) and keep the token secret. Use a **separate bot for testing**, and revoke the token (`/revoke`) if it ever leaks.

There are two ways to receive updates. A bot can only use one of them at a time.

### Option A: polling (no public URL needed)

```bash
export TELEGRAM_BOT_TOKEN=<token>
python manage.py runserver            # terminal 1
python manage.py poll_telegram        # terminal 2
```

`poll_telegram` deletes any registered webhook and then fetches updates with `getUpdates`. Your machine must be able to reach `api.telegram.org`. If it needs a proxy, set `HTTPS_PROXY`.

### Option B: webhook (what production uses)

Telegram must be able to reach your server over public HTTPS, so run a tunnel (for example `cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`).

```bash
export TELEGRAM_BOT_TOKEN=<token>
export TELEGRAM_WEBHOOK_SECRET=<long random string: letters, digits, _ and - only>
export ALLOWED_HOSTS=<tunnel host name>      # or * for local testing only
python manage.py runserver
python manage.py set_telegram_webhook https://<tunnel host name>
```

Check the registration with `https://api.telegram.org/bot<TOKEN>/getWebhookInfo` (the `url` field must match and `last_error_message` should be empty).

### Testing with an Iranian phone number

By design, `telegram-start` rejects Iranian numbers. To test the bot with your own Iranian number, set `TELEGRAM_ALLOW_IRANIAN=1` **for testing only**. With `DJANGO_DEBUG=0` the server refuses to start while this flag is on.

## Configuration

All settings are read from environment variables.

| Variable | Default | Description |
|---|---|---|
| `DJANGO_DEBUG` | `1` | Set to `0` in production. Enables the production safety checks |
| `DJANGO_SECRET_KEY` | dev value | Required (real random value) when `DJANGO_DEBUG=0` |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names. `*` is rejected in production |
| `TELEGRAM_BOT_TOKEN` | empty | Bot token. Empty means "dev mode": Telegram calls are printed instead of sent |
| `TELEGRAM_BOT_USERNAME` | empty | Optional. When the token is set, the real username is fetched with `getMe` and used for `bot_url` |
| `TELEGRAM_WEBHOOK_SECRET` | empty | Secret checked on every webhook request. Required in production |
| `TELEGRAM_ALLOW_IRANIAN` | `0` | Testing only: allow Iranian numbers to use Telegram |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Celery broker |
| `CELERY_EAGER` | `1` when debugging, else `0` | Run tasks inline without a worker |
| `SMS_BACKEND` | console backend | Dotted path of the SMS backend (see below) |
| `KAVENEGAR_API_KEY` | empty | Kavenegar API key |
| `KAVENEGAR_TEMPLATE` | `verify` | Verify Lookup template name (`kavenegar_backend`) |
| `KAVENEGAR_SENDER` | empty | Sender line number (`kavenegar_send_backend`) |

`.env.example` lists these variables as a template. The project does **not** load `.env` files by itself; export the variables or configure them in your process manager.

The SMS text lives in `OTP_SMS_TEXT` in `config/settings.py` and is intentionally in Persian. All other user-facing text (bot messages, API errors, command output) is in English.

## Management commands

| Command | Purpose |
|---|---|
| `python manage.py set_telegram_webhook https://your-domain.com` | Register the webhook, including the secret token |
| `python manage.py poll_telegram [--once]` | Local testing: receive updates with `getUpdates` instead of a webhook |
| `python manage.py test_sms 09121234567` | Send a test SMS directly through the configured backend |

## SMS providers

`SMS_BACKEND` points to a function `backend(phone, code)`:

| Backend | Description |
|---|---|
| `apps.accounts.sms.console_backend` | Default. Logs the code to the console (development) |
| `apps.accounts.sms.kavenegar_send_backend` | Kavenegar plain SMS with your own text and sender line (`KAVENEGAR_SENDER`, no template needed, the account needs credit) |
| `apps.accounts.sms.kavenegar_backend` | Kavenegar Verify Lookup, uses an approved template with a `%token` placeholder (`KAVENEGAR_TEMPLATE`) |

```bash
export SMS_BACKEND=apps.accounts.sms.kavenegar_send_backend
export KAVENEGAR_API_KEY=<key>
export KAVENEGAR_SENDER=<your line number>
python manage.py test_sms 09XXXXXXXXX
```

To use another provider, write a function with the signature `(phone, code)` in `apps/accounts/sms.py` and point `SMS_BACKEND` at it. API keys never appear in error messages or logs.

## Running the tests

```bash
pip install -r requirements.txt
pytest
```

The suite covers the full Telegram flow (eligibility rules, token expiry and single use, wrong secret, forwarded or mismatching contacts, phone number normalisation, code verification and reuse), SMS verification, registration and profile rules, polling, the Kavenegar backends (all network calls are mocked), username detection and the production safety checks. No test talks to the real Telegram or Kavenegar servers.

## Production checklist

1. Set `DJANGO_DEBUG=0`, a real `DJANGO_SECRET_KEY` and `ALLOWED_HOSTS`. With `DJANGO_DEBUG=0` the server **refuses to start** if it detects unsafe settings: the default secret key, `ALLOWED_HOSTS=*`, `TELEGRAM_ALLOW_IRANIAN=1`, a missing bot token or webhook secret, the console SMS backend, or `CELERY_EAGER=1`.
2. Use a **dedicated production bot**, separate from the one used for testing. Keep its token only in the server environment.
3. Run **Redis and a Celery worker**: `celery -A config worker -Q sms -l info`. Without a worker the webhook still answers `200`, but no message reaches the user.
4. Serve the app over **HTTPS** and make sure your proxy forwards the `X-Telegram-Bot-Api-Secret-Token` header.
5. Register the webhook once: `python manage.py set_telegram_webhook https://your-domain.com`.
6. Use **PostgreSQL** instead of the default SQLite. The webhook relies on `select_for_update` to prevent race conditions, which SQLite does not support.
7. `poll_telegram`, `test_sms`, `TELEGRAM_ALLOW_IRANIAN` and the console backends are for local testing only.

## Design decisions and security notes

- **`OTPCode.channel = "tg"`.** The column is `max_length=5`. Using the short value `"tg"` avoids a schema migration on a busy table. Switching to a readable value such as `telegram` only needs one `AlterField`.
- **OTP target.** Codes for Telegram use the target `u{user_id}:tg:{phone}` with the phone in normalised international digits. The per-user target stops two accounts from invalidating each other's codes. Phones are normalised (`0912...` and `+98912...` both become `98912...`) because Telegram sends numbers with the country code and without `+`.
- **Contact checks.** `contact.user_id == from.id` rejects contacts forwarded from someone else. The number is then compared with the account's number after normalisation.
- **Webhook authentication.** The secret header is compared with `hmac.compare_digest`. A missing or wrong secret returns `403`.
- **Single-use, short-lived links.** A link is burned after the contact step, whether it succeeded or not.
- **Codes are never stored in clear text.** Only an HMAC of the code is stored. After 5 failed attempts the code is locked, and a successful verification consumes it.
- **No secret leakage.** Network errors from Telegram or Kavenegar are converted into short messages that do not contain request URLs, so tokens and keys do not end up in logs.
- **Audit trail.** Successful verifications create an `AuditLog` row with the channel, the normalised phone and the client IP.
- **Bot username.** The link is built with the username returned by `getMe`, so a misspelled `TELEGRAM_BOT_USERNAME` cannot produce a dead link.

## Project layout

```
.
├── manage.py
├── pytest.ini
├── requirements.txt
├── .env.example
├── config/
│   ├── settings.py          # environment-driven settings
│   ├── prod_checks.py       # refuses unsafe production settings
│   ├── celery.py            # Celery app
│   └── urls.py
└── apps/accounts/
    ├── models.py            # User, OTPCode, TelegramLink, AuditLog
    ├── otp.py               # request_otp / verify_otp
    ├── views.py             # all endpoints and the webhook handler
    ├── urls.py
    ├── tasks.py             # send_otp_telegram, send_telegram_message, send_otp_sms
    ├── telegram_api.py      # Bot API client, bot username detection
    ├── sms.py               # SMS backends (console, Kavenegar)
    ├── phone_utils.py       # phone normalisation and validation
    ├── throttles.py
    ├── management/commands/ # set_telegram_webhook, poll_telegram, test_sms
    ├── migrations/
    └── tests_*.py
```

## Integrating into an existing project

If your project already has users, OTP and SMS code, keep those and take only the Telegram parts:

- Add `Channel.TELEGRAM = "tg"` to your OTP channel enum.
- Extend `request_otp` so that for the Telegram channel it enqueues `send_otp_telegram(chat_id, code)` and uses the `chat_id` as the recipient. Route the task to your `sms` queue in `CELERY_TASK_ROUTES`.
- Copy the `TelegramLink` model, `telegram_api.py`, `phone_utils.py`, the three Telegram endpoints and their URLs, and the `TELEGRAM_*` settings.
- Use your own `verify_otp`, throttle classes and audit logging instead of the ones in this project.
- Skip `register/`, `login/`, `me/` and the SMS endpoints if you already have equivalents.

## Known limitations

- The Telegram flow has been tested end to end with a real bot using an **Iranian** phone number (with `TELEGRAM_ALLOW_IRANIAN=1`). It has not been tested with a real **foreign** number; the matching logic is covered by automated tests.
- Kavenegar is the only SMS provider implemented.
- Expired `OTPCode` and `TelegramLink` rows are not purged automatically; schedule a cleanup job if the tables grow.
- SQLite is the default database and is meant for development only.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `telegram-start` returns `400` | The phone is missing, already verified or Iranian (and `TELEGRAM_ALLOW_IRANIAN` is off) |
| `401` after a few minutes | The access token expired (the default lifetime is 5 minutes); log in again or use `token/refresh/` |
| `telegram-start` returns `429` | More than 5 requests in an hour; wait or restart the dev server (the throttle cache is in memory) |
| Bot link opens `telegram.org` | The username in the link is not a real bot. Check the bot's `@username` in Telegram |
| Bot answers "invalid or expired link" | The link was already used, replaced by a newer link, or older than 10 minutes. Request a new one |
| Webhook returns `403` | `TELEGRAM_WEBHOOK_SECRET` differs between the server and the registered webhook; run `set_telegram_webhook` again |
| Webhook works but no message arrives | No Celery worker is running (`CELERY_EAGER=0`), or the worker cannot reach `api.telegram.org` |
| `poll_telegram` cannot connect | `api.telegram.org` is unreachable from your machine; use a system-wide VPN or set `HTTPS_PROXY` |
| `set_telegram_webhook` says a variable is not set | Export `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET` in the same shell |
| Server refuses to start with `DJANGO_DEBUG=0` | The error lists the unsafe settings to fix |
| `getWebhookInfo` shows `last_error_message` | Telegram cannot reach your server; check the domain, HTTPS and proxy headers |
| SMS not received | Run `python manage.py test_sms <number>` and read the Kavenegar `status` and `message` in the error |