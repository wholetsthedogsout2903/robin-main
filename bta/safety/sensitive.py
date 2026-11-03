"""Deterministic secret detection and scrubbing.

Used for prompts (CR-2.7), knowledge entries (UK-1.5), and anything written to logs (CR-2.2).
Results name the kind of secret only, never the value.
"""

import re

_PATTERNS = {
    "password": re.compile(
        r"\b(password|passwd|pwd|passcode|pass phrase|passphrase)\b\s*(is|=|:)\s*\S+", re.I
    ),
    "api_token": re.compile(
        r"\b(sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}"
        r"|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
    ),
    "token": re.compile(r"\b(api[_ -]?key|secret|token|bearer)\b\s*(is|=|:)\s*[A-Za-z0-9_\-./+]{12,}", re.I),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "totp_secret": re.compile(r"\b(totp|otp|2fa|mfa)\s*(secret|seed|key)?\s*(is|=|:)\s*[A-Z2-7 ]{16,}\b", re.I),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
}
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SIN = re.compile(r"\b\d{3}[ -]\d{3}[ -]\d{3}\b")


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def _numbers(pattern: re.Pattern, text: str, min_len: int):
    for m in pattern.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if len(digits) >= min_len and _luhn_ok(digits):
            yield m


def find_secrets(text: str) -> list[str]:
    """Return the kinds of secret found in `text`, e.g. ["password", "card_number"]."""
    kinds = [k for k, p in _PATTERNS.items() if p.search(text)]
    if any(True for _ in _numbers(_CARD, text, 13)):
        kinds.append("card_number")
    if any(True for _ in _numbers(_SIN, text, 9)):
        kinds.append("sin")
    return kinds


_PERSONAL = {
    "government_id": re.compile(
        r"(\b(driver'?s?\s+licen[cs]e|licen[cs]e\s*(no|number)|passport|social\s+(security|insurance)|ssn|sin"
        r"|government\s+id|national\s+id|tax\s+id)\b|\b(dl|licen[cs]e)\s*#)\W{0,5}(no\.?|number|#)?\W{0,3}[A-Z0-9-]*\d[A-Z0-9 -]{3,}", re.I),
    "bank_account": re.compile(
        r"\b(account|acct|a/c|routing|transit|iban|chequing|checking|savings)\b\W{0,5}(no\.?|number|#)?\W{0,3}"
        r"\d[\d -]{4,}\d", re.I),
    "date_of_birth": re.compile(r"\b(dob|d\.o\.b\.?|date\s+of\s+birth|birth\s*date|birthday|born)\b", re.I),
}
_LONG_NUMBER = re.compile(r"(?<![\d-])\d{9}(?!\d)|(?<![\d-])\d{12,18}(?![\d-])")  # not a 10/11-digit phone


def find_personal_ids(text: str) -> list[str]:
    """BK-1.5a: the kinds of personal identifier in `text` (government ID, bank or card account number, date of
    birth), on top of find_secrets. Never the value."""
    kinds = [k for k in find_secrets(text) if k in ("ssn", "sin", "card_number")]
    kinds += [k for k, p in _PERSONAL.items() if p.search(text)]
    if "bank_account" not in kinds and _LONG_NUMBER.search(text):
        kinds.append("bank_account")
    return list(dict.fromkeys(kinds))


def scrub(text: str) -> str:
    """Replace anything that looks like a secret with [REDACTED] before it is logged (CR-2.2)."""
    for p in _PATTERNS.values():
        text = p.sub("[REDACTED]", text)
    for pattern, n in ((_CARD, 13), (_SIN, 9)):
        for m in list(_numbers(pattern, text, n)):
            text = text.replace(m.group(), "[REDACTED]")
    return text


# GA-3.6: page fields whose values must never reach an LLM.
SENSITIVE_FIELD_HINT = re.compile(
    r"(password|passwd|card|cc-|cvv|cvc|security code|expir|ssn|social security|social insurance|\bsin\b"
    r"|passport|tax id|national id|driver'?s? licen[cs]e|government id)",
    re.I,
)
