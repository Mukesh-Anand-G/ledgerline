"""Turn the strings the model copies off the page into Python values."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime

from dateutil import parser as dateparser

_CURRENCY_CLEAN = re.compile(
    r"(?i)\b(?:inr|usd|eur|gbp|rs|re)\.?(?=\s|\d|$)|[₹$€£]|/-",
)
_MULTIPLIER_RE = re.compile(
    r"^\s*([+-]?\d+(?:,\d+)*(?:\.\d+)?)\s*(lakh|lakhs|lac|lacs|crore|crores|cr)\b",
    re.IGNORECASE,
)
_EXPLICIT_DATE_RE = re.compile(r"^\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\s*$")
_ISO_DATE_RE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")


def parse_decimal(value) -> Decimal | None:
    """Parse Indian / US formatted currency strings into exact Decimal(2)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"))
    if isinstance(value, (int, float)):
        return Decimal(str(value)).quantize(Decimal("0.01"))
    text = str(value).strip()
    if not text:
        return None
    cleaned = _CURRENCY_CLEAN.sub("", text).strip()
    if not cleaned:
        return None
    mult_match = _MULTIPLIER_RE.match(cleaned)
    if mult_match:
        num_str = mult_match.group(1).replace(",", "")
        unit = mult_match.group(2).lower()
        base = Decimal(num_str)
        factor = Decimal(100000) if unit.startswith("la") else Decimal(10000000)
        return (base * factor).quantize(Decimal("0.01"))

    cleaned = cleaned.replace(",", "").replace(" ", "").rstrip(".")
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"Cannot parse amount {value!r}") from exc


def parse_amount(value) -> float | None:
    """'₹ 1,23,456.00' -> 123456.0"""
    dec = parse_decimal(value)
    return float(dec) if dec is not None else None


def format_quantity(value) -> str:
    """Format quantity as integer string if whole number, else stripped decimal."""
    if value is None or value == "":
        return "0"
    dec = parse_decimal(value)
    if dec is None:
        return str(value).strip()
    if dec == dec.to_integral_value():
        return str(int(dec))
    return f"{dec.normalize():f}"


def parse_date(value, *, dayfirst: bool = True) -> date | None:
    """Parse vendor dates. Indian vendors print DD/MM/YYYY; US vendors print MM/DD/YYYY."""
    if not value:
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    iso_m = _ISO_DATE_RE.match(text)
    if iso_m:
        return date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))
    exp_m = _EXPLICIT_DATE_RE.match(text)
    if exp_m:
        a, b, year = int(exp_m.group(1)), int(exp_m.group(2)), int(exp_m.group(3))
        if dayfirst:
            day, month = (a, b) if b <= 12 else (b, a)
        else:
            month, day = (a, b) if a <= 12 else (b, a)
        return date(year, month, day)
    return dateparser.parse(text, dayfirst=dayfirst).date()


def parse_email_sent_date(raw_text: str) -> date | None:
    """Extract the RFC-2822 Date header from an .eml document if present."""
    for line in raw_text.splitlines()[:20]:
        if line.strip() == "":
            break
        if line.lower().startswith("date:"):
            raw_date = line.split(":", 1)[1].strip()
            try:
                return parsedate_to_datetime(raw_date).date()
            except Exception:
                return None
    return None
