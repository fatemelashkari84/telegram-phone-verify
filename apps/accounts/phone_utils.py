import re


DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", (phone or "").translate(DIGIT_MAP))
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("09") and len(digits) == 11:
        digits = "98" + digits[1:]
    return digits


def is_iranian(phone: str) -> bool:
    d = normalize_phone(phone)
    return d.startswith("98") or (d.startswith("09") and len(d) == 11)


def otp_target(user) -> str:
    return f"u{user.id}:tg:{normalize_phone(user.phone)}"


def is_valid_phone_input(raw: str) -> bool:
    raw = (raw or "").translate(DIGIT_MAP).strip()
    digits = normalize_phone(raw)
    if raw.startswith("+") or raw.startswith("00"):
        return 8 <= len(digits) <= 15
    if digits.startswith("98") and len(digits) == 12:
        return True
    return False
