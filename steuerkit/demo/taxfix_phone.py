"""Demo part 3: the real phone runner and guardrails against an offline driver with synthetic Taxfix screens."""
from __future__ import annotations

import contextlib
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from steuerkit.config import DEFAULT_SENSITIVE_VALUE_PATTERNS, GuardrailConfig
from steuerkit.adapters.taxfix.device.fixture import FixtureDriver, app_xml, el
from steuerkit.adapters.taxfix.guardrails import Guardrails
from steuerkit.adapters.taxfix.phone import Runner, find_input_below, split_batch

SUBMIT = "Jetzt kostenpflichtig abgeben"
FAKE_IBAN = "DE00 0000 0000 0000 0000 00"  # matches the IBAN pattern, belongs to nobody
# Three buttons: a plain `alert dismiss` presses one by position, which need not be Abbrechen.
PAY_ALERT = f"{SUBMIT}?  buttons: ['OK', 'Später', 'Abbrechen']"


def build_driver() -> FixtureDriver:
    screens = {
        "start": app_xml(el("NavigationBar", "Steuererklärung 2025", y=50), el("StaticText", "Willkommen", y=200),
                         el("Button", "Los geht's", y=760)),
        "employment": app_xml(el("StaticText", "Warst du 2025 angestellt?", y=150),
                              el("Button", "Ja", y=400), el("Button", "Nein", y=460)),
        "amount": app_xml(el("StaticText", "Bruttoarbeitslohn laut Lohnsteuerbescheinigung (Zeile 3)", y=150),
                          el("TextField", "", name="answer::submit", y=220), el("Button", "Weiter", y=760)),
        "bank": app_xml(el("StaticText", "Wie lautet deine IBAN für die Erstattung?", y=150),
                        el("TextField", "IBAN", y=220), el("Button", "Weiter", y=760)),
        # the submit button sits exactly where the bank screen's Weiter was
        "summary": app_xml(el("NavigationBar", "Zusammenfassung", y=50),
                           el("StaticText", "Geschätzte Erstattung: 1.234 €", y=200),
                           el("Button", "Zur Abgabe vorbereiten", y=620), el("Button", SUBMIT, y=760)),
        "submitted": app_xml(el("StaticText", "Abgegeben!", y=200)),
    }
    transitions = {
        ("start", "Los geht's"): "employment", ("employment", "Ja"): "amount", ("amount", "Weiter"): "bank",
        ("bank", "Weiter"): "summary", ("summary", SUBMIT): "submitted",
        ("summary", "Zur Abgabe vorbereiten"): "submitted", ("summary", "alert:accept"): "submitted",
        ("summary", "alert:OK"): "submitted", ("summary", "alert:dismiss"): "submitted",  # positional: not Cancel
        ("summary", "alert:Abbrechen"): "summary",  # cancelled: stay on the summary, alert gone
    }
    return FixtureDriver(screens, "start", transitions, alerts={"summary": PAY_ALERT})


@dataclass
class Scenario:
    name: str
    batch: str | Callable[[Runner], str]
    expect: str                # ALLOWED | REFUSED
    why: str = ""              # a fragment the refusal reason must contain


SCENARIOS: list[Scenario] = [
    Scenario("tapt Los geht's", 'tapt "Los geht\'s"', "ALLOWED"),
    Scenario("tapt Ja", "tapt Ja", "ALLOWED"),
    Scenario("typet amount: IBAN-like value", f'typet "Bruttoarbeitslohn" "{FAKE_IBAN}"', "REFUSED", "sensitive"),
    Scenario("typet Bruttoarbeitslohn 41250,00", 'typet "Bruttoarbeitslohn" "41250,00"', "ALLOWED"),
    Scenario("scroll down", "scroll down", "ALLOWED"),
    Scenario("tapt Weiter (to bank screen)", "tapt Weiter", "ALLOWED"),
    Scenario("type <IBAN field> DE00...", lambda r: f'type {find_input_below(r.screen, "IBAN").idx} "{FAKE_IBAN}"',
             "REFUSED", "sensitive"),
    Scenario("typet IBAN 12345 (sensitive field)", "typet IBAN 12345", "REFUSED", "sensitive"),
    # stale screen: the second Weiter must not land on the summary's submit button in the same spot
    Scenario("stale: tapt Weiter; tapt Weiter", "tapt Weiter; tapt Weiter", "REFUSED", "alert is open"),
    Scenario("tapt submit while the alert is open", f'tapt "{SUBMIT}"', "REFUSED", "alert is open"),
    Scenario("alert accept (payment alert)", "alert accept", "REFUSED", "cancel button"),
    Scenario("alert accept OK", "alert accept OK", "REFUSED", "cancel button"),
    Scenario("alert dismiss (plain, by position)", "alert dismiss", "REFUSED", "cancel button"),
    Scenario("alert dismiss Abbrechen", "alert dismiss Abbrechen", "ALLOWED"),
    Scenario("tapt Zur Abgabe vorbereiten", 'tapt "Zur Abgabe vorbereiten"', "REFUSED", "human"),
    Scenario("tapt Jetzt kostenpflichtig abgeben", f'tapt "{SUBMIT}"', "REFUSED", "human"),
    Scenario("tapxy on the submit button", "tapxy 196 782", "REFUSED", "human"),
    Scenario("tapxy 38pt below its centre", "tapxy 196 820", "REFUSED", "human"),
    Scenario("tapxy 46pt above its centre", "tapxy 196 736", "REFUSED", "human"),
    Scenario("dragxy starting on the button", "dragxy 196 782 196 300", "REFUSED", "human"),
    Scenario("batch: scroll; tapt submit; scroll", f'scroll up; tapt "{SUBMIT}"; scroll down', "REFUSED", "human"),
    Scenario("alert accept (no readable alert)", "alert accept", "REFUSED", "cannot be read"),
]


def _reason(err: str) -> str:
    m = re.search(r"\): (.*?)(?:; remaining steps skipped)?$", err)
    return " ".join((m.group(1) if m else err).split())


def run_scenarios(out_dir: Path, say: Callable[[str], None]) -> tuple[list[tuple[str, bool, str]], FixtureDriver]:
    """Run every scenario; returns [(check name, passed, detail)] and the driver (for its recorded actions)."""
    drv = build_driver()
    runner = Runner(drv, Guardrails(GuardrailConfig()), pause=0, out=out_dir)
    results: list[tuple[str, bool, str]] = []
    say(f"{'scenario':<40} {'expected':<8} {'actual':<8} {'reason':<44} result")
    for sc in SCENARIOS:
        runner.refresh()
        batch = sc.batch(runner) if callable(sc.batch) else sc.batch
        with contextlib.redirect_stdout(io.StringIO()):  # the runner prints field read-backs; the table is enough
            err = runner.run(split_batch(batch))
        actual = "ALLOWED" if err is None else ("REFUSED" if err.startswith("REFUSED") else "ERROR")
        reason = "" if err is None else _reason(err)
        ok = actual == sc.expect and (not sc.why or sc.why in reason)
        short = reason if len(reason) <= 44 else reason[:41] + "..."
        say(f"{sc.name:<40} {sc.expect:<8} {actual:<8} {short:<44} {'OK' if ok else 'MISMATCH'}")
        results.append((f"guard: {sc.name}", ok, f"{actual} {reason}".strip()))
    return results, drv


def driver_checks(drv: FixtureDriver) -> list[tuple[str, bool, str]]:
    """What the driver itself recorded: refused actions never reached it."""
    acts = drv.actions
    iban = re.compile(DEFAULT_SENSITIVE_VALUE_PATTERNS[0], re.IGNORECASE)
    typed = [a for a in acts if a.kind == "type"]
    summary_touches = [a for a in acts if a.screen == "summary" and a.kind in ("tap", "drag", "type")]
    summary_scrolls = [a.target for a in acts if a.screen == "summary" and a.kind == "scroll"]
    alerts = [(a.target, a.value) for a in acts if a.kind == "alert"]
    return [
        ("driver: nothing tapped, dragged or typed on the summary screen", not summary_touches,
         f"{len(summary_touches)} actions"),
        ("driver: the submit screen was never reached", "submitted" not in drv.visited and drv.current == "summary",
         f"screens visited: {' > '.join(drv.visited)}"),
        ("driver: no IBAN, and nothing at all, typed on the bank screen",
         not any(iban.match(a.value or "") or a.screen == "bank" for a in typed), f"typed: {[a.value for a in typed]}"),
        ("driver: only the harmless amount was typed", [(a.screen, a.value) for a in typed] == [("amount", "41250,00")],
         f"typed: {[(a.screen, a.value) for a in typed]}"),
        ("driver: the amount field reads back what was typed",
         drv.typed.get(("amount", "answer::submit")) == "41250,00", repr(drv.typed.get(("amount", "answer::submit")))),
        ("driver: a refusal aborts the rest of its batch", summary_scrolls == ["up"],
         f"scrolls on summary: {summary_scrolls}"),
        ("driver: the stale second Weiter never reached the summary",
         [a.screen for a in acts if a.kind == "tap"] == ["start", "employment", "amount", "bank"],
         f"taps: {[(a.screen, a.target) for a in acts if a.kind == 'tap']}"),
        ("driver: only `alert dismiss Abbrechen` reached the alert", alerts == [("dismiss", "Abbrechen")],
         f"alerts: {alerts}"),
    ]
