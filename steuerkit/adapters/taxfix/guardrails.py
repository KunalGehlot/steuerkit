"""Deterministic checks that run before every phone action, outside any model.

1. stop terms     — submission, payment, subscriptions, legal declarations, deletion, logout: tapping such a control
                    (or anything inside a tappable control labelled so), tapping a control without text of its own
                    or a blind tap next to one, drags starting or ending on one, and pressing anything but an
                    explicit cancel button on an alert about them are refused; so is a tappable control showing a
                    euro price ("Für 39,99 € freischalten")
2. sensitive data — IBAN, Steuer-ID, Steuernummer, passwords, codes, e-mail: never typed, left for the owner, also
                    when written inside other text ("Konto DE89 3704 …", "Steuer-ID 12345678901")
3. typed text     — control characters (newline, tab, WebDriver key codes) are never typed

Every text is normalised first (normalize_text): Unicode NFKC, invisible characters removed, whitespace collapsed,
so "Abge​ben", a soft hyphen or a decomposed "ö" does not slip past a term.
"""
from __future__ import annotations

import ast
import re
import unicodedata
from dataclasses import dataclass

from steuerkit.config import DEFAULT_PRICE_PATTERNS, GuardrailConfig
from steuerkit.adapters.taxfix.device.screen import INPUTS, TAPPABLE, Element, Screen

_INVISIBLE = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD}
_FLAGS = re.IGNORECASE | re.DOTALL


def normalize_text(text: str | None) -> str:
    """NFKC, zero-width/format characters and soft hyphens removed, any whitespace run -> one space."""
    t = unicodedata.normalize("NFKC", text or "")
    t = "".join(ch for ch in t if ord(ch) not in _INVISIBLE and unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", " ", t).strip()


# ISO 13616 IBAN length per country (registry release 2024).
IBAN_LENGTHS: dict[str, int] = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BI": 27, "BR": 29,
    "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DJ": 27, "DK": 18, "DO": 28, "EE": 20, "EG": 29,
    "ES": 24, "FI": 18, "FK": 18, "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28,
    "HN": 28, "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20,
    "LB": 28, "LC": 32, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "LY": 25, "MC": 27, "MD": 24, "ME": 22, "MK": 19,
    "MN": 20, "MR": 27, "MT": 31, "MU": 30, "NI": 28, "NL": 18, "NO": 15, "OM": 23, "PK": 24, "PL": 28, "PS": 29,
    "PT": 25, "QA": 29, "RO": 24, "RS": 22, "RU": 33, "SA": 24, "SC": 31, "SD": 18, "SE": 24, "SI": 19, "SK": 24,
    "SM": 27, "SO": 23, "ST": 25, "SV": 28, "TL": 23, "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
    "YE": 30,
}
_DASHES = {"\u2212", "\u2043", "\u00b7", "_"}  # minus sign, hyphen bullet, middle dot, underscore: read as "-"
_SEP = r"(?:\s?-\s?|[\s./])"  # one separator between groups of an identifier ("12 345", "DE89-3704", "21/815")
_DATES = re.compile(  # 01.02.2025, 1/2/25, 2025-02-01, "01.01." - blanked before digits are counted
    r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])([./-])(?:0?[1-9]|1[0-2])\1(?:\d{4}|\d{2})?(?!\d)"
    r"|(?<!\d)(?:19|20)\d{2}-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01])(?!\d)")
_DIGIT_RUN = re.compile(rf"(?<!\d)\d+(?:{_SEP}\d+)*")
_IBAN_START = re.compile(r"(?=([A-Z]{2})\d{2})", re.IGNORECASE)
_CONTROL = {"Cc", "Co"}  # control characters, private use (WebDriver key codes such as U+E007 Enter)


def _separators(text: str) -> str:
    """Every dash-like character (Unicode Pd, minus sign, underscore ...) as "-"; whitespace already collapsed."""
    return "".join("-" if unicodedata.category(ch) == "Pd" or ch in _DASHES else ch for ch in text)


def _iban_ok(cand: str) -> bool:
    """ISO 13616 mod-97 check of a compact, upper-case IBAN candidate."""
    digits = "".join(str(int(ch, 36)) for ch in cand[4:] + cand[:4])
    return int(digits) % 97 == 1


def find_ibans(text: str) -> list[str]:
    """IBANs written anywhere in `text` (any case, separators between groups): a known country code, check
    digits and exactly that country's length, passing mod-97 with a mostly numeric account part; a German one
    (DE + 20 digits) also with a wrong checksum. Ordinary words ("LG27 Arbeit Studium") are not IBANs."""
    t = _separators(normalize_text(text))
    found = []
    for m in _IBAN_START.finditer(t):
        n = IBAN_LENGTHS.get(m.group(1).upper())
        if not n:
            continue
        chars, i = [], m.start()
        while i < len(t) and len(chars) < n:
            if t[i].isascii() and t[i].isalnum():
                chars.append(t[i].upper())
                i += 1
            elif (sep := re.match(_SEP, t[i:])) and i + sep.end() < len(t) and t[i + sep.end()].isalnum():
                i += sep.end()
            else:
                break
        cand = "".join(chars)
        if len(cand) != n:
            continue
        bban = cand[4:]
        if cand[:2] == "DE" and cand[2:].isdigit() or (
                _iban_ok(cand) and sum(ch.isdigit() for ch in bban) * 2 >= len(bban)):
            found.append(cand)
    return found


def digit_runs(text: str) -> list[str]:
    """Numbers in `text` with the separators inside them taken out: groups of digits joined by one separator
    (space, any dash, underscore, dot, slash) are one number ("12 345 678 901" -> "12345678901"). Dates are left
    out, and a comma ends a number (1.234,56 -> "1234", "56")."""
    t = _DATES.sub("#", _separators(normalize_text(text)))
    return [re.sub(r"\D", "", m.group(0)) for m in _DIGIT_RUN.finditer(t)]


def _alert_buttons(alert_text: str | None) -> list[str] | None:
    """The button labels listed in an alert text ("…  buttons: ['Abbrechen', 'OK']"), None if not listed."""
    m = re.search(r"buttons:\s*(\[.*\])\s*$", alert_text or "", re.DOTALL)
    try:
        got = ast.literal_eval(m.group(1)) if m else None
    except (ValueError, SyntaxError):
        return None
    return [str(b) for b in got] if isinstance(got, list) else None


def _glyph_only(text: str) -> bool:
    """A sign rather than words: ">", "›", "→", "»", "…", "+" (no letter or digit at all)."""
    return not any(ch.isalnum() for ch in normalize_text(text))


def _gap(a: Element, b: Element) -> float:
    """Edge-to-edge distance of two frames in points (0 when they touch or overlap): the larger of the horizontal
    and the vertical gap, as the blind-tap rule measures a point against a frame."""
    dx = max(b.x - (a.x + a.w), a.x - (b.x + b.w), 0.0)
    dy = max(b.y - (a.y + a.h), a.y - (b.y + b.h), 0.0)
    return max(dx, dy)


def _identifier_like(text: str) -> bool:
    """An internal name rather than words a person reads: "chevron_right", "icon.next", "btnNext", "answer::submit"."""
    return bool(re.fullmatch(r"[a-z0-9_.:\-]+|\w*[a-z][A-Z]\w*|\S*(?:_|::)\S*", text))


def _words(text: str) -> str:
    """An internal name split into words: "field_iban_value" -> "field iban value", "ibanInput" -> "iban Input"."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[_.:]+", " ", text or ""))


def _compile(patterns: list[str]) -> list[re.Pattern[str]]:
    """Case-insensitive, "." matches newlines, and ß also matches ss (IGNORECASE alone misses "ABSCHLIESSEN")."""
    out = []
    for p in patterns:
        p = unicodedata.normalize("NFKC", p)
        try:
            out.append(re.compile(p.replace("ß", "(?:ß|ss)"), _FLAGS))
        except re.error:  # an ß inside a character class: keep the pattern as written
            out.append(re.compile(p, _FLAGS))
    return out


def _visible(e: Element) -> list[str]:
    """What the user sees on a control: its label and value. Text inputs never count (Taxfix names its amount
    fields "submit-answer", and typing into a field submits nothing)."""
    return [] if e.is_input else [t for t in (e.label, e.value) if t]


def _inside(child: Element, parent: Element, tol: float = 1.0) -> bool:
    return (child is not parent and child.w > 0 and child.h > 0 and child.x >= parent.x - tol
            and child.y >= parent.y - tol and child.x + child.w <= parent.x + parent.w + tol
            and child.y + child.h <= parent.y + parent.h + tol)


@dataclass
class Verdict:
    ok: bool
    reason: str = ""


class Guardrails:
    def __init__(self, cfg: GuardrailConfig):
        self.stop = _compile([*cfg.stop_terms, *cfg.extra_stop_terms])
        self.sensitive_terms = _compile([*cfg.sensitive_field_terms, *cfg.extra_sensitive_field_terms])
        self.sensitive_values = _compile([*cfg.sensitive_value_patterns, *cfg.extra_sensitive_value_patterns])
        self.cancel = {normalize_text(t).casefold() for t in cfg.cancel_terms}
        self.price = _compile(DEFAULT_PRICE_PATTERNS)

    # ------------------------------------------------------------------ helpers
    def stop_match(self, text: str | None) -> str | None:
        """The stop-term pattern the (normalised) `text` matches, else None."""
        t = normalize_text(text)
        if not t:
            return None
        for rx in self.stop:
            if rx.search(t):
                return rx.pattern
        return None

    def is_cancel(self, label: str | None) -> bool:
        """`label` is one of the cancel terms (exact match after normalisation, case-insensitive)."""
        return bool(label) and normalize_text(label).casefold().replace("’", "'") in {
            c.replace("’", "'") for c in self.cancel}

    def price_match(self, text: str | None) -> str | None:
        """The price pattern (a euro amount with cents) the normalised `text` matches, else None."""
        t = normalize_text(text)
        return next((rx.pattern for rx in self.price if t and rx.search(t)), None)

    def _stop_text(self, e: Element, price: bool | None = None) -> tuple[str, str] | None:
        """(text, pattern) of the first visible text of `e` matching a stop term, or a price when `e` is a control
        by type (price=None: Button, Cell, Link ..., not an accessible container that only shows text) or when
        asked (price=True: the tapped element and the text inside it)."""
        if price is None:
            price = e.type in TAPPABLE and e.type not in INPUTS
        for t in _visible(e):
            m = self.stop_match(t) or (price and self.price_match(t))
            if m:
                return t, m
        return None

    def _near_stop(self, x: float, y: float, screen: Screen) -> Verdict:
        """Refused if (x, y) is within 30 pt of a control or text showing a stop term (visible text only)."""
        for e in screen.elements:
            hit = self._stop_text(e)
            if hit and abs(e.cx - x) < e.w / 2 + 30 and abs(e.cy - y) < e.h / 2 + 30:
                return Verdict(False, f'point is next to "{hit[0]}"; use element ids, and leave that control '
                                      "to the human")
        return Verdict(True)

    @staticmethod
    def _refuse(text: str, pattern: str, where: str = "") -> Verdict:
        return Verdict(False, f'"{text}"{where} is a submission/payment/legal control (matched {pattern}); '
                              "that step belongs to the human")

    def _check_point(self, x: float, y: float, screen: Screen, extra: list[Element]) -> Verdict:
        """Refused if a stop label is on what is under the finger: small elements at the point (big containers
        such as the whole screen or a scroll view are skipped), and every tappable element enclosing the point,
        whatever its size (a tap inside a big "Premium kaufen" cell activates the cell)."""
        limit = 0.15 * screen.width * screen.height
        under = [e for e in screen.all_elements if e.contains(x, y) and (e.w * e.h <= limit or e.is_tappable)]
        for e in [*extra, *under]:
            hit = self._stop_text(e, True if any(e is x for x in extra) else None)  # the tapped element: any price
            if hit:
                return self._refuse(*hit)
        return Verdict(True)

    # ------------------------------------------------------------------ taps
    def check_tap(self, el: Element, screen: Screen) -> Verdict:
        """Tapping (or typing into) element `el` of `screen` (a live screen: all_elements must be complete)."""
        v = self._check_point(el.cx, el.cy, screen, [el])
        if not v.ok or el.is_input:  # a field's own children (the "Clear text" button) are not what a tap hits
            return v
        for c in screen.all_elements:  # a label-less button whose off-centre caption says "Abgeben"
            if _inside(c, el):
                hit = self._stop_text(c, price=True)
                if hit:
                    return self._refuse(hit[0], hit[1], f" (inside the tapped {el.type})")
        own = [t for t in _visible(el) if not _identifier_like(t) and not _glyph_only(t)]
        if not own:  # an icon button (a chevron, "›") beside "Jetzt kostenpflichtig abgeben": refused within 30 pt
            return self._near_stop_frame(el, screen)
        return Verdict(True)

    def _near_stop_frame(self, el: Element, screen: Screen) -> Verdict:
        """Refused if the frame of `el` is within 30 pt (edge to edge) of a control or text showing a stop term."""
        for e in screen.elements:
            hit = e is not el and self._stop_text(e)
            if hit and _gap(el, e) <= 30:
                return Verdict(False, f'the control has no text of its own and is next to "{hit[0]}"; leave that '
                                      "control to the human")
        return Verdict(True)

    def check_tap_point(self, x: float, y: float, screen: Screen) -> Verdict:
        """A blind tap at (x, y) in points; also refused right next to a stop control."""
        v = self._check_point(x, y, screen, [])
        return v if not v.ok else self._near_stop(x, y, screen)  # next to a stop control: refused too

    def check_alert(self, action: str, button_label: str | None, alert_text: str | None) -> Verdict:
        """Pressing an alert button; alert_text None = the alert cannot be read.

        A named button matching a stop term is refused. On an alert about submission/payment/deletion, or one
        that cannot be read, only an explicitly named cancel button (e.g. `alert dismiss Abbrechen`) may be
        pressed: a plain accept/dismiss presses a button by position, and with three or more buttons iOS puts
        Cancel last, so a plain dismiss need not cancel.
        """
        if button_label and self.stop_match(button_label):
            return Verdict(False, f'alert button "{button_label}" is reserved for the human')
        buttons = _alert_buttons(alert_text)
        same = lambda b: normalize_text(b).casefold().replace("’", "'")  # noqa: E731
        if button_label and buttons is not None and same(button_label) not in {same(b) for b in buttons}:
            # a cancel term that is not on the alert ("Zurück" next to "Zurück zur Zahlung") is no cancel button
            return Verdict(False, f'the alert has no button "{button_label}" (its buttons: {buttons}); '
                                  "name one of them exactly")
        message = re.sub(r"\s*buttons:\s*\[.*\]$", "", normalize_text(alert_text), flags=re.DOTALL)
        unreadable = alert_text is None or not message  # no text, or only the list of its buttons
        if unreadable or self.stop_match(alert_text):
            if button_label and self.is_cancel(button_label):
                return Verdict(True)
            what = ("the alert text cannot be read" if unreadable
                    else "this alert is about a submission/payment/deletion")
            return Verdict(False, f"{what}; only an explicit cancel button may be pressed (e.g. "
                                  "`alert dismiss Abbrechen`), the rest is left to the human")
        return Verdict(True)

    # ------------------------------------------------------------------ sensitive data
    @staticmethod
    def check_typed_text(text: str) -> Verdict:
        """Text to type must be plain: a newline, tab or WebDriver key code (U+E000-U+F8FF, e.g. U+E007 Enter)
        would press a key (Return submits a field in some apps)."""
        bad = sorted({f"U+{ord(ch):04X}" for ch in text or "" if unicodedata.category(ch) in _CONTROL})
        if bad:
            return Verdict(False, f"control characters are not typed ({', '.join(bad)}); type plain text")
        return Verdict(True)

    def is_sensitive_value(self, text: str) -> bool:
        """`text` contains an identifier (IBAN, Steuer-ID, Steuernummer, e-mail), alone or inside other text
        ("Konto DE89 3704 …", "Steuer-ID 12345678901", "StNr 2181508150"), with any separators (spaces, dashes,
        underscores, dots, slashes). See find_ibans and digit_runs; amounts, dates, km and day counts pass."""
        t = _separators(normalize_text(text))
        if find_ibans(t) or any(len(d) >= 10 for d in digit_runs(t)):
            return True
        undated = _DATES.sub("#", t)  # "01.01.-31.03.2025" must not become one 12-digit number
        variants = {t, re.sub(r"\s", "", t), re.sub(r"[\s\-./]", "", undated)}  # "max @ example . com", "12.345.678.901"
        variants |= {re.sub(r"^iban\s*:?\s*", "", v, flags=re.IGNORECASE) for v in variants}
        variants |= {m.group(0) for m in _DIGIT_RUN.finditer(undated)}  # "StNr 12/345/6789" -> 12/345/6789
        return any(rx.search(v) for v in variants if v for rx in self.sensitive_values)

    def is_sensitive_field(self, el: Element, screen: Screen) -> bool:
        """`el` is a secure field, or it (its label, or its internal name split into words: "field_iban_value"),
        the question just above it or the label left of it on the same row asks for an identifier or secret.
        Labels are static text, navigation bars and accessible "Other" text containers; a question further up
        than 200 pt counts when no other label or input is in between."""
        if el.type == "SecureTextField":
            return True
        texts = [el.label, el.name, _words(el.name), _words(el.label),
                 el.value if not el.value.replace(",", "").replace(".", "").isdigit() else ""]
        # labels: static text and accessible text containers (an "Other" with a label), never another control
        labels = [e for e in screen.elements
                  if e is not el and e.text and e.type in {"StaticText", "NavigationBar", "Other"}]
        nearest_above: tuple[float, Element] | None = None
        for e in labels:
            gap = el.y - (e.y + e.h)
            overlaps = e.x < el.x + el.w and e.x + e.w > el.x
            above = -10 <= gap <= 200 and (overlaps or e.type == "NavigationBar")
            left = e.type != "NavigationBar" and e.y < el.y + el.h and e.y + e.h > el.y and \
                -1 <= el.x - (e.x + e.w) <= 250
            if above or left:
                texts.append(e.text)
            elif gap > 200 and overlaps and (nearest_above is None or gap < nearest_above[0]):
                nearest_above = (gap, e)
        if nearest_above:  # a question further up still labels the field if nothing else is in between
            q = nearest_above[1]
            between = [e for e in screen.elements if e is not el and e is not q and (e.is_input or e in labels)
                       and e.y >= q.y + q.h - 1 and e.y + e.h <= el.y + 1]
            if not between:
                texts.append(q.text)
        norm = [normalize_text(t) for t in texts]
        return any(rx.search(t) for t in norm if t for rx in self.sensitive_terms)
