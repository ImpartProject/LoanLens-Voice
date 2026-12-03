"""PII detection + masking for Indian financial documents (Aadhaar, PAN, phone, card, account, IFSC, email)."""
from __future__ import annotations

import re
from collections import Counter

_AADHAAR = re.compile(r"(?<!\d)([2-9]\d{3})[\s-]?(\d{4})[\s-]?(\d{4})(?!\d)")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_ACCT = re.compile(r"(?i)(a/c|acct|account)[^\d]{0,15}(\d{9,18})")


def _luhn(num: str) -> bool:
    d = [int(c) for c in num[::-1]]
    s = sum(d[0::2]) + sum(sum(divmod(x * 2, 10)) for x in d[1::2])
    return s % 10 == 0


def _card_spans(text: str):
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn(digits):
            yield m


def find(text: str) -> Counter:
    """Return Counter of PII kinds found (never the values)."""
    c: Counter = Counter()
    if not isinstance(text, str) or not text:
        return c
    spans = list(_card_spans(text))
    c["card"] = len(spans)
    rest = text
    for m in reversed(spans):
        rest = rest[: m.start()] + " " + rest[m.end():]
    c["aadhaar"] = len(_AADHAAR.findall(rest))
    c["pan"] = len(_PAN.findall(text))
    c["phone"] = len(_PHONE.findall(text))
    c["email"] = len(_EMAIL.findall(text))
    c["ifsc"] = len(_IFSC.findall(text))
    c["account"] = len(_ACCT.findall(text))
    return +c


def mask(text: str) -> str:
    """Mask PII, keeping the last 4 digits of identifiers (useful for support without exposing the value)."""
    if not isinstance(text, str) or not text:
        return text
    spans = list(_card_spans(text))
    out = text
    for m in reversed(spans):
        raw = m.group()
        digits = re.sub(r"\D", "", raw)
        trail = raw[len(raw.rstrip(" -")):]
        out = out[: m.start()] + f"[CARD-****{digits[-4:]}]" + trail + out[m.end():]
    out = _ACCT.sub(lambda m: f"{m.group(1)} [ACCT-****{m.group(2)[-4:]}]", out)
    out = _AADHAAR.sub(lambda m: "[AADHAAR-****" + m.group(3) + "]", out)
    out = _PAN.sub("[PAN]", out)
    out = _PHONE.sub("[PHONE]", out)
    out = _EMAIL.sub("[EMAIL]", out)
    out = _IFSC.sub("[IFSC]", out)
    return out


def redact_with_report(text: str) -> tuple[str, dict]:
    found = find(text)
    return mask(text), dict(found)
