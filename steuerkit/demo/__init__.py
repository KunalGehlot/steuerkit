"""`python -m steuerkit demo`: the whole flow on synthetic data, offline (no phone, no network, no model, no config).

1. advise: the real profile/deadline/signal code and the real `run_advise`, with a canned (pre-written) analysis
2. review: the real review-plan code on a synthetic ledger
3. phone: the real command runner and guardrails against an offline driver with synthetic Taxfix screens
4. personas: synthetic returns through the real estimator, with checks on the outcome (see `personas.py`)
"""
from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Callable

from steuerkit.advise.advisor import run_advise
from steuerkit.advise.profile import load_profile, year_rows
from steuerkit.advise.signals import analyse, signal_rules
from steuerkit.config import Config
from steuerkit.demo import personas as personas_part
from steuerkit.demo import taxfix_phone as phone_part
from steuerkit.demo.canned import CANNED_LABEL, CannedAnalysis, fixture_text
from steuerkit.ingest.cache import Cache
from steuerkit.ingest.statements import load_statements
from steuerkit.ledger import Ledger
from steuerkit.plan import run_plan
from steuerkit.review import write_review_md

DEMO_DATE = date(2026, 11, 16)  # fixed, so deadlines and URGENT flags are the same on every run
MARKER = ".steuerkit-demo"  # written into the output folder; only a folder with it is ever wiped
STATEMENT_YEARS = (2022, 2023, 2024)
REVIEW_YEAR = 2023
EXPECTED_SIGNALS: dict[int, dict[str, int]] = {
    2022: {"blocked_account": 3, "university": 3, "language_course": 1, "transfer_abroad_in": 1, "transit": 1,
           "visa_residence": 1, "job_search": 1},
    2023: {"blocked_account": 1, "university": 1, "transit": 4, "job_search": 1, "equipment": 1, "salary": 2},
    2024: {"salary": 12, "transit": 6, "transfer_abroad_out": 3, "books": 1, "learning": 1},
}
# the plan in precheck-2023.md: what must (not) happen to the ledger
EXPECT_CONFIRMED = {"D001", "D002", "D004", "D005"}
EXPECT_REJECTED = {"S001", "D003"}
EXPECT_UNTOUCHED = {"D006", "D007", "D008"}  # D006 mismatch, D007 skip, D008 has no plan row


class Checks:
    """Collects expected-outcome checks and prints one line each."""

    def __init__(self, out: Callable[[str], None]):
        self.out, self.total, self.failed = out, 0, 0

    def check(self, name: str, ok: bool, detail: str = "", *, show: bool = True) -> None:
        self.total += 1
        self.failed += not ok
        if show or not ok:
            self.out(f"  [{'ok' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail and not ok else ""))


def prepare_out_dir(out_dir: Path) -> str | None:
    """Start clean. Returns an error message instead of touching a folder that is not a previous demo output."""
    if out_dir.exists():
        if not out_dir.is_dir():
            return f"{out_dir} exists and is not a folder"
        if (out_dir / MARKER).is_file():
            shutil.rmtree(out_dir)
        elif any(out_dir.iterdir()):
            return f"{out_dir} exists and does not look like a previous demo output (no {MARKER}); not touching it"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MARKER).write_text("written by `python -m steuerkit demo`; this folder may be deleted and recreated\n")
    return None


def _config(out_dir: Path) -> Config:
    cfg = Config(base_dir=out_dir, tax_year=2025, profile=json.loads(fixture_text("profile.json")))
    for y in STATEMENT_YEARS:  # the same layout a real run uses: input/<year>/statements/
        d = cfg.statements_dir.parent.parent / str(y) / "statements"
        d.mkdir(parents=True, exist_ok=True)
        (d / "bank.csv").write_text(fixture_text(f"statements-{y}.csv"), encoding="utf-8")
    return cfg


def _advise(out_dir: Path, say: Callable[[str], None], chk: Checks) -> None:
    cfg = _config(out_dir)
    say("\n== 1. advise: deadlines and statement signals are computed in code; the analysis text is canned ==")
    say(f"!! The analysis text below is {CANNED_LABEL}. No model is called. Demo date: {DEMO_DATE:%d.%m.%Y}.")
    prof = load_profile(cfg)
    say(f"Persona (fictional): Max Mustermann, from {prof.home_country}, arrived {prof.arrived_in_germany}, "
        f"{prof.german_study.name} at {prof.german_study.institution}, job at Muster GmbH from 2023-11.")
    llm = CannedAnalysis()
    advice = run_advise(cfg, llm, rounds=1, ask=False, out=say, today=DEMO_DATE)
    path = cfg.work_root / "advice.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(f"> **Demo:** the analysis in this file is {CANNED_LABEL}; only the year table and the "
                    f"computed checks are produced by code.\n\n" + text, encoding="utf-8")
    years = prof.scope_years(cfg.tax_year, DEMO_DATE)
    rows = year_rows(prof, years, DEMO_DATE)
    say("\nYear table (computed, no model):")
    for r in rows:
        say(f"  {r.year}  resident: {r.residency:<27} studying: {'yes' if r.studying else 'no ':<3} "
            f"earlier return: {r.prior:<8} {r.note}{'  ** URGENT **' if r.urgent else ''}")
    txns = load_statements(cfg.all_statements_dirs, base=cfg.base_dir, llm=None, cache=Cache(cfg.work_root / "cache"),
                           log=lambda _: None)
    analysis = analyse(txns, years, {}, signal_rules(None))
    got: dict[int, dict[str, int]] = {}
    for s in analysis.summaries:
        got.setdefault(s.year, {})[s.rule_id] = s.n
    say("\nStatement signals (bookings per rule):")
    for y in years:
        say(f"  {y}: " + (", ".join(f"{k} {v}" for k, v in sorted(got.get(y, {}).items())) or "(no statements)"))
    say(f"\nAdvice written to {path}")
    say("\nChecks:")
    chk.check("analysis came from the canned fixture, exactly once", llm.calls == ["record_advice"])
    chk.check("advice.md carries the canned label", CANNED_LABEL in path.read_text(encoding="utf-8"))
    chk.check("advice.md has a plan line for every year in scope",
              [p["year"] for p in advice["year_plan"]] == years and all(f"| {y} |" in text for y in years))
    chk.check("only 2022 is URGENT (voluntary window ends 31.12.2026)",
              [r.year for r in rows if r.urgent] == [2022], str([r.year for r in rows if r.urgent]))
    chk.check("2024 is marked as assessed", next(r for r in rows if r.year == 2024).prior == "assessed")
    chk.check("statement signals match the expected counts", got == EXPECTED_SIGNALS, str(got))


def _review(out_dir: Path, say: Callable[[str], None], chk: Checks) -> None:
    say("\n== 2. review: a decision table applied to a synthetic ledger (real plan code) ==")
    cfg = _config(out_dir)
    ledger_path = cfg.ledger_path_for(REVIEW_YEAR)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(fixture_text("ledger-2023.json"), encoding="utf-8")
    plan_path = ledger_path.parent / "precheck.md"
    plan_path.write_text(fixture_text("precheck-2023.md"), encoding="utf-8")
    ledger = Ledger.load(ledger_path)
    review_md = ledger_path.parent / "review.md"

    def save() -> None:
        ledger.save(ledger_path)
        write_review_md(ledger, review_md)

    lines: list[str] = []
    n = run_plan(ledger, plan_path, save, inp=lambda _: "y", out=lines.append)
    for ln in lines:
        say("  " + ln)
    by = {s: {f.id for f in ledger.facts if f.status == s} for s in ("confirmed", "rejected", "proposed")}
    say(f"  ledger now: confirmed {sorted(by['confirmed'])}, rejected {sorted(by['rejected'])}, "
        f"still proposed {sorted(by['proposed'])}")
    say(f"  review sheet: {review_md}")
    d5, d6 = ledger.get("D005"), ledger.get("D006")
    say("\nChecks:")
    chk.check("plan applied 6 decisions (3 confirm, 2 reject, 1 edit)", n == 6, str(n))
    chk.check("confirmed ids are exactly the confirm and edit rows", by["confirmed"] == EXPECT_CONFIRMED, str(by))
    chk.check("rejected ids are exactly the reject rows", by["rejected"] == EXPECT_REJECTED, str(by))
    chk.check("the edit changed the value (84.00 -> 42.00)", d5 is not None and d5.value == 42.0)
    chk.check("the mismatched row (D006) was listed and NOT applied",
              any("D006: plan says" in ln for ln in lines) and d6 is not None and d6.status == "proposed"
              and d6.value == 195.0)
    chk.check("skip row and row-less fact stayed proposed", EXPECT_UNTOUCHED <= by["proposed"], str(by))
    chk.check("review.md written", review_md.is_file() and "D001" in review_md.read_text(encoding="utf-8"))


def _phone(out_dir: Path, say: Callable[[str], None], chk: Checks) -> None:
    say("\n== 3. phone runner + guardrails: real code, offline fixture driver, synthetic Taxfix screens ==")
    results, drv = phone_part.run_scenarios(out_dir / "phone", say)
    say("\nChecks on what reached the driver:")
    for name, ok, detail in results:
        chk.check(name, ok, detail, show=False)
    for name, ok, detail in phone_part.driver_checks(drv):
        chk.check(name, ok, detail)


def _personas(out_dir: Path, say: Callable[[str], None], chk: Checks, names: list[str] | None,
              render_packages: personas_part.PackageHook | None) -> None:
    say("\n== 4. personas: synthetic returns through the real estimator ==")
    for name, ok, detail in personas_part.run_personas(out_dir / "personas", names, out=say,
                                                       render_packages=render_packages):
        chk.check(name, ok, detail)


def run_demo(out_dir: Path, *, out: Callable[[str], None] = print, personas: list[str] | None = None,
             parts: set[str] | None = None, render_packages: personas_part.PackageHook | None = None) -> int:
    """Run the parts (default: all) into out_dir; 0 when every expected outcome happened, else non-zero.

    `parts` picks from {"advise", "review", "phone", "personas"}; `personas` names the personas to run
    (default: all); `render_packages(ret, year_folder)` is called per persona return and lists the files it wrote.
    """
    parts = set(parts) if parts else {"advise", "review", "phone", "personas"}
    unknown = parts - {"advise", "review", "phone", "personas"}
    if unknown:
        out(f"demo: unknown part(s) {sorted(unknown)}")
        return 2
    out_dir = Path(out_dir)
    err = prepare_out_dir(out_dir)
    if err:
        out(f"demo: {err}")
        return 2
    chk = Checks(out)
    out("steuerkit demo: synthetic data, fully offline (no phone, network, model call or config.yaml)")
    out(f"Output folder: {out_dir}")
    for key, part in (("advise", _advise), ("review", _review), ("phone", _phone)):
        if key in parts:
            part(out_dir, out, chk)
    if "personas" in parts:
        _personas(out_dir, out, chk, personas, render_packages)
    out("")
    if chk.failed:
        out(f"demo: {chk.failed} of {chk.total} checks FAILED")
        return 1
    out(f"demo: all {chk.total} checks passed")
    return 0
