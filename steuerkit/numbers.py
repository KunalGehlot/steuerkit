"""Locale-tolerant number and date parsing (German first: 1.234,56 and 14.03.2025)."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

_DATE_FORMATS = ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%Y/%m/%d", "%d.%m.%Y %H:%M", "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%b-%y")


def parse_number(s: Any) -> float | None:
    """'1.234,56' -> 1234.56, '-89,00' -> -89.0, '1,234.56' -> 1234.56, '220' -> 220.0, '12.03.2025' -> None."""
    if isinstance(s, bool) or s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    if not isinstance(s, str):
        return None
    t = s.strip()
    for junk in ("€", "EUR", "Euro", " ", " ", " ", "'"):
        t = t.replace(junk, "")
    if not t:
        return None
    neg = False
    if t.endswith("-"):  # '123,45-' (some bank exports)
        neg, t = True, t[:-1]
    if t.startswith("+"):
        t = t[1:]
    elif t.startswith(("-", "−")):
        neg, t = (not neg), t[1:]
    if not re.fullmatch(r"[\d.,]+", t) or not re.search(r"\d", t):
        return None

    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")  # 1.234,56
        else:
            t = t.replace(",", "")  # 1,234.56
    elif "," in t:
        parts = t.split(",")
        if len(parts) == 2 and 1 <= len(parts[1]) <= 2:
            t = t.replace(",", ".")  # 1234,56
        elif all(len(p) == 3 for p in parts[1:]):
            t = t.replace(",", "")  # 1,234 (thousands)
        elif len(parts) > 2 and len(parts[-1]) == 3 and all(len(p) == 2 for p in parts[1:-1]):
            t = t.replace(",", "")  # 1,25,000 (lakh/crore digit grouping)
        elif len(parts) == 2:
            t = t.replace(",", ".")
        else:
            return None
    elif "." in t:
        parts = t.split(".")
        if len(parts) > 2:
            if all(len(p) == 3 for p in parts[1:]):
                t = t.replace(".", "")  # 1.234.567
            else:
                return None  # looks like a date
        elif len(parts[1]) == 3 and len(parts[0]) <= 3 and parts[0] != "0":
            t = t.replace(".", "")  # German thousands: 1.234
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


_SYMBOLS = {"€": "EUR", "₹": "INR", "$": "USD", "£": "GBP"}

# ISO 4217 alphabetic codes (active), so that three letters like "DER" are not taken for a currency.
ISO_4217 = frozenset("""
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF
CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG
HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA
MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD
RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX
USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWG
""".split())


def norm_currency(s: Any, default: str | None = None) -> str | None:
    """'inr' -> 'INR', '€' -> 'EUR', '₹' -> 'INR'; anything that is not an ISO 4217 code, a symbol or a
    preset alias (Rs) -> default."""
    from steuerkit.countries import currency_alias_map  # late: presets own the country-specific aliases

    t = str(s or "").strip().strip("()").strip()
    if t.upper() in _SYMBOLS:
        return _SYMBOLS[t.upper()]
    if t.casefold() in currency_alias_map():
        return currency_alias_map()[t.casefold()]
    return t.upper() if t.upper() in ISO_4217 else default


def is_currency(unit: str | None) -> bool:
    """Units that are money: ISO codes such as EUR or INR (km, days, text, bool, date are not)."""
    return bool(unit) and re.fullmatch(r"[A-Z]{3}", unit or "") is not None


def parse_date(s: Any) -> date | None:
    if s is None:
        return None
    if isinstance(s, datetime):
        return s.date()
    if isinstance(s, date):
        return s
    t = str(s).strip().strip('"')
    if not t:
        return None
    if "T" in t and re.match(r"\d{4}-\d{2}-\d{2}T", t):
        t = t.split("T", 1)[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def looks_like_date(s: str) -> bool:
    return bool(re.fullmatch(r"\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s*|\s*\d{4}-\d{2}-\d{2}\s*", s))


def format_de(v: float, decimals: int = 2) -> str:
    """1234.5 -> '1234,50' (no thousands separator; what most input fields accept)."""
    return f"{v:.{decimals}f}".replace(".", ",")
