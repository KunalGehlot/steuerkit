"""Deterministic checks that run before every phone action, outside any model.

1. stop terms     — submission, payment, subscriptions, legal declarations, deletion, logout: tapping such a control
                    (or anything inside a tappable control labelled so), blind taps next to one, drags starting or
                    ending on one, and pressing anything but an explicit cancel button on an alert about them are
                    refused
2. sensitive data — IBAN, Steuer-ID, Steuernummer, passwords, codes, e-mail: never typed, left for the owner

Every text is normalised first (normalize_text): Unicode NFKC, invisible characters removed, whitespace collapsed,
so "Abge​ben", a soft hyphen or a decomposed "ö" does not slip past a term.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from steuerkit.config import GuardrailConfig
from steuerkit.adapters.taxfix.device.screen import Element, Screen

_INVISIBLE = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD}
_FLAGS = re.IGNORECASE | re.DOTALL


def normalize_text(text: str | None) -> str:
    """NFKC, zero-width/format characters and soft hyphens removed, any whitespace run -> one space."""
    t = unicodedata.normalize("NFKC", text or "")
    t = "".join(ch for ch in t if ord(ch) not in _INVISIBLE and unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", " ", t).strip()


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

    def _stop_text(self, e: Element) -> tuple[str, str] | None:
        for t in _visible(e):
            m = self.stop_match(t)
            if m:
                return t, m
        return None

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
            hit = self._stop_text(e)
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
                hit = self._stop_text(c)
                if hit:
                    return self._refuse(hit[0], hit[1], f" (inside the tapped {el.type})")
        return Verdict(True)

    def check_tap_point(self, x: float, y: float, screen: Screen) -> Verdict:
        """A blind tap at (x, y) in points; also refused right next to a stop control."""
        v = self._check_point(x, y, screen, [])
        if not v.ok:
            return v
        for e in screen.elements:  # blind taps next to a stop control are refused too (visible text only)
            hit = self._stop_text(e)
            if hit and abs(e.cx - x) < e.w / 2 + 30 and abs(e.cy - y) < e.h / 2 + 30:
                return Verdict(False, f'point is next to "{hit[0]}"; use element ids, and leave that control '
                                      "to the human")
        return Verdict(True)

    def check_alert(self, action: str, button_label: str | None, alert_text: str | None) -> Verdict:
        """Pressing an alert button; alert_text None = the alert cannot be read.

        A named button matching a stop term is refused. On an alert about submission/payment/deletion, or one
        that cannot be read, only an explicitly named cancel button (e.g. `alert dismiss Abbrechen`) may be
        pressed: a plain accept/dismiss presses a button by position, and with three or more buttons iOS puts
        Cancel last, so a plain dismiss need not cancel.
        """
        if button_label and self.stop_match(button_label):
            return Verdict(False, f'alert button "{button_label}" is reserved for the human')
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
    def is_sensitive_value(self, text: str) -> bool:
        """`text` looks like an identifier (IBAN, Steuer-ID, Steuernummer, e-mail), also with its separators
        (spaces, dashes, dots, slashes) or a leading "IBAN" taken out."""
        t = normalize_text(text)
        compact = re.sub(r"[\s\-./]", "", t)
        variants = {t, compact}
        variants |= {re.sub(r"^iban\s*:?\s*", "", v, flags=re.IGNORECASE) for v in variants}
        return any(rx.search(v) for v in variants if v for rx in self.sensitive_values)

    def is_sensitive_field(self, el: Element, screen: Screen) -> bool:
        """`el` is a secure field, or it, the question just above it or the label left of it on the same row
        asks for an identifier or secret."""
        if el.type == "SecureTextField":
            return True
        texts = [el.label, el.name, el.value if not el.value.replace(",", "").replace(".", "").isdigit() else ""]
        for e in screen.elements:
            if e is el:
                continue
            gap = el.y - (e.y + e.h)
            above = e.type in {"StaticText", "NavigationBar"} and -10 <= gap <= 200 and \
                (e.x < el.x + el.w and e.x + e.w > el.x or e.type == "NavigationBar")
            left = e.type == "StaticText" and e.y < el.y + el.h and e.y + e.h > el.y and \
                -1 <= el.x - (e.x + e.w) <= 250
            if above or left:
                texts.append(e.text)
        norm = [normalize_text(t) for t in texts]
        return any(rx.search(t) for t in norm if t for rx in self.sensitive_terms)
