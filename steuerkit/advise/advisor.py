"""advise: profile + every statement + all ledgers -> savings, obligations, challenges, questions.

Round 1 analyses; you answer the questions; round 2 re-analyses with your answers. Answers tied to
a year become confirmed facts in that year's ledger (and from there intake, the estimate and the packages); situation answers
go to work/profile.json. Output: work/advice.md and work/advice.json.
Next steps: intake -> estimate -> package.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Callable

from steuerkit.advise.knowledge import RULE_IDS, rule, rulebook_text
from steuerkit.advise.profile import (Profile, YearRow, _yes, load_profile, render_year_rows, run_intake,
                                    save_profile, year_rows)
from steuerkit.advise.signals import Analysis, analyse, legend, signal_rules
from steuerkit.config import Config
from steuerkit.countries import CountryPreset, preset_for
from steuerkit.ingest.cache import Cache
from steuerkit.ingest.catalog import FIELDS, catalog_text, default_category, default_unit
from steuerkit.ingest.statements import Txn, load_statements
from steuerkit.ledger import Fact, Ledger, Source
from steuerkit.numbers import parse_date, parse_number

ANSWER_TYPES = ["yes_no", "number_eur", "number", "date", "text", "choice"]
MAX_QUESTIONS = 12


def _arr(item: dict, required: list[str]) -> dict:
    return {"type": "array", "items": {"type": "object", "properties": item, "required": required}}


_YEARS = {"type": "array", "items": {"type": "integer"}}
_REFS = {"type": "array", "items": {"type": "string"}}

ADVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "3-6 sentences: the situation across years and the biggest levers"},
        "year_plan": _arr({
            "year": {"type": "integer"},
            "recommendation": {"type": "string", "enum": ["file_return", "file_for_loss_determination", "consider",
                                                          "not_needed", "too_late", "need_info"]},
            "reason": {"type": "string"},
            "priority": {"type": "integer", "minimum": 1, "maximum": 3},
        }, ["year", "recommendation", "reason", "priority"]),
        "opportunities": _arr({
            "title": {"type": "string"}, "rule_id": {"type": "string"}, "years": _YEARS,
            "mechanism": {"type": "string", "description": "cause -> mechanism -> effect for this person"},
            "evidence": {**_REFS, "description": "2025/D003, s1:r57, signal ids, profile fields"},
            "est_amount_eur": {"type": ["number", "null"], "description": "sum of evidenced amounts only, else null"},
            "status": {"type": "string", "enum": ["ready", "needs_info", "needs_document", "unlikely"]},
            "next_step": {"type": "string"},
        }, ["title", "rule_id", "years", "mechanism", "evidence", "status", "next_step"]),
        "obligations": _arr({
            "title": {"type": "string"}, "rule_id": {"type": "string"}, "years": _YEARS,
            "why": {"type": "string"}, "evidence": _REFS, "next_step": {"type": "string"},
        }, ["title", "rule_id", "years", "why", "next_step"]),
        "challenges": _arr({
            "target": {"type": "string", "description": "fact id or statement ref"},
            "issue": {"type": "string"}, "rule_id": {"type": "string"}, "fix": {"type": "string"},
        }, ["target", "issue", "rule_id", "fix"]),
        "questions": _arr({
            "id": {"type": "string", "description": "stable snake_case id, e.g. tuition_paid_2023"},
            "year": {"type": ["integer", "null"]},
            "rule_id": {"type": "string"},
            "question": {"type": "string"},
            "why": {"type": "string", "description": "what the answer unlocks or rules out"},
            "answer_type": {"type": "string", "enum": ANSWER_TYPES},
            "options": {"type": "array", "items": {"type": "string"}},
            "target": {"type": "string", "enum": ["ledger", "profile"]},
            "field": {"type": "string", "description": "catalog field key (ledger answers)"},
            "category": {"type": "string"},
            "priority": {"type": "integer", "minimum": 1, "maximum": 3},
        }, ["id", "question", "why", "answer_type", "target", "priority", "rule_id"]),
    },
    "required": ["summary", "year_plan", "opportunities", "obligations", "challenges", "questions"],
}

SYSTEM_TEMPLATE = """You are a meticulous German income-tax analyst working for an employee who came to Germany as an international student. You review their whole history across years — profile, every bank statement, the documents already in the yearly ledgers — and find every legitimate way to lower their tax, everything they are obliged to declare, and every claim that would not hold up.

Work like an auditor on their side:
- Trace each finding from cause to mechanism to effect for THIS person, citing a rule id from the rulebook (e.g. "master's tuition paid in a year with little income -> loss, by law carried back first unless the carry-back is waived on application (then entirely), otherwise carried forward -> offsets a later salary year").
- Ground everything in evidence: ledger refs (2025/D003), statement refs (s1:r57), signal ids, profile fields. No evidence means it's a question, not a finding.
- Be critical: challenge facts that look private, reimbursed, scholarship-funded, booked in the wrong year, duplicated, or not deductible (German courses, deposits, gifts, own transfers, blocked-account payouts).
- Obligations matter as much as savings: foreign capital income, foreign income in the arrival year, benefits. Never suggest leaving anything out.
- The year table (residency, deadlines, existing Bescheide) is computed — use it, don't recompute dates.
- est_amount_eur only as a sum of evidenced amounts; never estimate the tax effect (Taxfix computes it).
- Ask only what changes the outcome, most valuable first, at most {max_q} per round, each answerable in one line. Don't repeat answered questions.
  target "ledger" + a catalog field for amounts/days/km tied to one year (they become confirmed facts for that year's entry sheet);
  target "profile" for situation facts. Special profile ids: prior_return_YYYY (choice: none / filed / assessed) and flag_<name> (yes_no) update the profile directly.
- Present "arguable" rules as optional, with the risk stated.

Rulebook:
{rules}

Statement signal legend:
{legend}

Catalog fields:
{catalog}"""


# ------------------------------------------------------------------------------- context
def build_context(*, today: date, years: list[int], prof: Profile, rows: list[YearRow], analysis: Analysis,
                  ledgers: dict[int, Ledger], preset: CountryPreset | None = None) -> str:
    parts = [f"# Today: {today.isoformat()}. Years in scope: {', '.join(map(str, years))}",
             "## Profile", prof.render()]
    if preset:
        parts += ["## Home country (preset facts)", preset.facts()]
    parts += ["## Year table (computed)", render_year_rows(rows)]
    parts.append("## Salary credits by payer and month (from statements)")
    if analysis.employment:
        for y, payers in sorted(analysis.employment.items()):
            parts.append(f"{y}: " + "; ".join(f"{p}: months {m}" for p, m in payers.items()))
    else:
        parts.append("(none detected)")
    parts.append("## Ledgers")
    for y in years:
        led = ledgers.get(y)
        if not led:
            parts.append(f"### {y}: no ledger yet")
            continue
        active = [f for f in led.facts if f.status in ("proposed", "confirmed")]
        parts.append(f"### {y}: {len(active)} facts")
        parts += [f"{y}/{f.one_line()} [{f.status}]" for f in active[:120]]
    parts.append("## Statement signals per year")
    for y in years:
        sums = [s for s in analysis.summaries if s.year == y]
        parts.append(f"### {y}")
        parts += [f"- {s.line()}" for s in sums] or ["(no statements for this year)"]
    parts.append("## Money flows by counterparty")
    for y in years:
        parts.append(f"### {y}")
        parts += analysis.counterparties.get(y) or ["(no statements for this year)"]
    parts.append("## Computed checks")
    for i, o in analysis.reimbursements:
        parts.append(f"- possible reimbursement: {i.ref} +{i.money()} '{i.purpose[:50]}' matches expense {o.ref} "
                     f"{o.money()} on {o.date}")
    parts += [f"- {b}" for b in analysis.boundary]
    if not analysis.reimbursements and not analysis.boundary:
        parts.append("(nothing flagged)")
    parts.append("## Already answered — do not ask again")
    parts += [f"- [{a['id']}] {a['question']} -> {a['answer']}" for a in prof.answers] or ["(nothing yet)"]
    return "\n".join(parts)


# ------------------------------------------------------------------------------- answers
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def sanitize(advice: dict, years: list[int], prof: Profile) -> dict:
    seen_ids = {a["id"] for a in prof.answers}
    seen_q = {_norm(a["question"]) for a in prof.answers}
    qs, ids = [], set()
    for q in advice.get("questions", []):
        if q.get("id") in seen_ids or q.get("id") in ids or _norm(q.get("question", "")) in seen_q:
            continue
        if q.get("year") is not None and q["year"] not in years:
            q["year"] = None
        if q.get("answer_type") not in ANSWER_TYPES:
            q["answer_type"] = "text"
        ids.add(q.get("id"))
        qs.append(q)
    advice["questions"] = sorted(qs, key=lambda q: (q.get("priority", 3), q.get("year") or 0))[:MAX_QUESTIONS]
    return advice


def parse_answer(raw: str, q: dict) -> tuple[Any, str | None]:
    t = q.get("answer_type", "text")
    if t == "yes_no":
        v = _yes(raw)
        return (v, None) if v is not None else (None, "please answer y or n")
    if t in ("number_eur", "number"):
        v = parse_number(raw)
        return (v, None) if v is not None else (None, "please enter a number, e.g. 1234,56")
    if t == "date":
        d = parse_date(raw)
        return (d.isoformat(), None) if d else (None, "please enter a date, e.g. 2024-03-14")
    if t == "choice" and q.get("options"):
        opts = q["options"]
        if raw.isdigit() and 1 <= int(raw) <= len(opts):
            return opts[int(raw) - 1], None
        match = [o for o in opts if o.lower().startswith(raw.lower())]
        return (match[0], None) if match else (None, f"pick 1–{len(opts)}")
    return raw, None


def record_answer(q: dict, value: Any, prof: Profile, ledgers: dict[int, Ledger], cfg: Config) -> str:
    qid = str(q.get("id", ""))
    prof.answers.append({"id": qid, "question": q.get("question", ""), "answer": value, "year": q.get("year"),
                         "rule_id": q.get("rule_id")})
    if m := re.fullmatch(r"prior_return_(\d{4})", qid):
        if str(value).lower() in ("none", "filed", "assessed"):
            prof.prior_returns[m.group(1)] = str(value).lower()
        return "profile"
    if qid.startswith("flag_"):
        prof.flags[qid[5:]] = value
        return "profile"
    if q.get("target") == "ledger" and q.get("year"):
        y = int(q["year"])
        led = ledgers.get(y) or Ledger(tax_year=y)
        ledgers[y] = led
        fld = q.get("field") if q.get("field") in FIELDS else "answer"
        unit = {"number_eur": "EUR", "yes_no": "bool", "date": "date"}.get(q.get("answer_type", ""))
        led.add(Fact(
            category=q.get("category") or default_category(fld), field=fld, label=str(q.get("question", ""))[:160],
            value=value, unit=unit or default_unit(fld) or "text", tax_year=y,
            sources=[Source(file="advise", locator=qid)], origin="user", confidence=1.0, status="confirmed",
            notes=f"rule {q.get('rule_id')}: {q.get('why', '')}"[:300]))
        led.save(cfg.ledger_path_for(y))
        return f"ledger {y}"
    return "profile"


def ask_questions(questions: list[dict], prof: Profile, ledgers: dict[int, Ledger], cfg: Config, *,
                  inp: Callable[[str], str], out: Callable[[str], None], save: Callable[[], None]) -> int:
    if not questions:
        return 0
    out(f"\n{len(questions)} question(s), most valuable first. Blank = skip, ? = why, q = stop.")
    answered = 0
    for q in questions:
        yr = q.get("year")
        out(f"\n[{q.get('id')}] " + (f"({yr}) " if yr else "") + str(q.get("question", "")))
        if q.get("answer_type") == "choice" and q.get("options"):
            out("   " + "   ".join(f"{i}) {o}" for i, o in enumerate(q["options"], 1)))
        while True:
            raw = inp("   > ").strip()
            if raw == "?":
                out(f"   why: {q.get('why', '')}  [rule {q.get('rule_id')}]")
                continue
            if raw.lower() == "q":
                return answered
            if not raw:
                break
            value, err = parse_answer(raw, q)
            if err:
                out(f"   {err}")
                continue
            where = record_answer(q, value, prof, ledgers, cfg)
            save()
            answered += 1
            out(f"   saved ({where})")
            break
    return answered


# ------------------------------------------------------------------------------- output
REC_TEXT = {"file_return": "file a return", "file_for_loss_determination": "file to record the loss",
            "consider": "consider filing", "not_needed": "not needed", "too_late": "too late", "need_info": "need info"}


def write_advice(work_root: Path, advice: dict, rows: list[YearRow], analysis: Analysis, *, today: date,
                 rnd: int, pending: int = 0) -> Path:
    work_root.mkdir(parents=True, exist_ok=True)
    (work_root / "advice.json").write_text(json.dumps(advice, indent=2, ensure_ascii=False), encoding="utf-8")
    plan = {p["year"]: p for p in advice.get("year_plan", [])}
    esc = lambda s: str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")  # noqa: E731
    L = [f"# Year plan and findings — {today:%d.%m.%Y} (analysis round {rnd})", "",
         "> Not tax advice: a tool's analysis of your own data; you decide what to file. See README.", "",
         f"> {esc(advice.get('summary', ''))}", ""]
    if pending:
        L += [f"*{pending} answer(s) were recorded after this analysis — run `advise` again to fold them in.*", ""]
    L += ["## Years", "", "| Year | Resident | Studying | Earlier return | Deadline | Recommendation |",
          "|---|---|---|---|---|---|"]
    for r in rows:
        p = plan.get(r.year, {})
        rec = REC_TEXT.get(p.get("recommendation", ""), "—")
        L.append(f"| {r.year} | {r.residency} | {'yes' if r.studying else 'no'} | {r.prior} | "
                 f"{esc(r.note)}{' **URGENT**' if r.urgent else ''} | **{rec}** — {esc(p.get('reason', ''))} |")
    L += ["", "## Savings opportunities", "", "| # | Opportunity | Years | Status | Evidenced € | Next step |",
          "|---|---|---|---|---|---|"]
    opps = advice.get("opportunities", [])
    for i, o in enumerate(opps, 1):
        amt = f"{o['est_amount_eur']:,.2f}" if isinstance(o.get("est_amount_eur"), (int, float)) else "—"
        L.append(f"| {i} | {esc(o['title'])} | {', '.join(map(str, o.get('years', [])))} | {o.get('status')} | "
                 f"{amt} | {esc(o.get('next_step'))} |")
    for i, o in enumerate(opps, 1):
        r = rule(o.get("rule_id", ""))
        L += ["", f"**{i}. {o['title']}** — rule {o.get('rule_id')}"
              + (f" ({r.certainty}; {r.basis})" if r else " (rule not in rulebook — verify)"),
              f"- How it works for you: {o.get('mechanism', '')}",
              f"- Evidence: {', '.join(o.get('evidence', [])) or 'none yet'}"]
    L += ["", "## Must declare", ""]
    L += [f"- **{o['title']}** ({', '.join(map(str, o.get('years', [])))}, rule {o.get('rule_id')}): {o['why']} "
          f"→ {o['next_step']}" for o in advice.get("obligations", [])] or ["- nothing found"]
    L += ["", "## Challenged items", ""]
    L += [f"- `{c['target']}`: {c['issue']} → {c['fix']} (rule {c.get('rule_id')})"
          for c in advice.get("challenges", [])] or ["- none"]
    L += ["", "## Computed checks (no model involved)", ""]
    checks = [f"- {i.ref} +{i.money()} may reimburse {o.ref} {o.money()} ({o.date})"
              for i, o in analysis.reimbursements] + [f"- {b}" for b in analysis.boundary]
    L += checks or ["- nothing flagged"]
    L += ["", "## Open questions", ""]
    L += [f"- [{q['id']}] " + (f"({q['year']}) " if q.get("year") else "") + f"{q['question']} — *{q['why']}*"
          for q in advice.get("questions", [])] or ["- none"]
    used = sorted({x.get("rule_id") for k in ("opportunities", "obligations", "challenges")
                   for x in advice.get(k, []) if x.get("rule_id") in RULE_IDS})
    L += ["", "## Rules used", ""]
    for rid in used:
        r = rule(rid)
        L.append(f"- **{rid}** {r.title} — {r.basis} ({r.certainty})" + (f" — {r.source}" if r.source else ""))
    file_years = [y for y, p in sorted(plan.items()) if p.get("recommendation", "").startswith("file")]
    if file_years:
        L += ["", "## Next", ""]
        for y in file_years:
            L.append(f"- {y}: put that year's documents and statements in `input/{y}/`, then "
                     f"`python -m steuerkit --year {y} ingest && python -m steuerkit --year {y} review && "
                     f"python -m steuerkit --year {y} intake`, then `python -m steuerkit estimate "
                     f"work/{y}/return.yaml` and `python -m steuerkit package work/{y}/return.yaml` (see PLAYBOOK.md)")
    path = work_root / "advice.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path


# ------------------------------------------------------------------------------- main
def run_advise(cfg: Config, llm: Any, *, rounds: int = 2, ask: bool = True, inp: Callable[[str], str] = input,
               out: Callable[[str], None] = print, today: date | None = None,
               txns: list[Txn] | None = None) -> dict:
    today = today or date.today()
    prof = load_profile(cfg)

    def save() -> None:
        save_profile(cfg, prof)

    if ask:
        run_intake(prof, lambda: prof.scope_years(cfg.tax_year, today), inp=inp, out=out, save=save)
    years = prof.scope_years(cfg.tax_year, today)
    if txns is None:
        dirs = cfg.all_statements_dirs  # advise reads every year, not just cfg.tax_year
        out("\nReading statements in " + (", ".join(str(d) for d in dirs) or str(cfg.statements_dir)))
        txns = load_statements(dirs, base=cfg.base_dir, llm=llm, cache=Cache(cfg.work_root / "cache"),
                               log=out)
    ledgers = {y: Ledger.load(p) for y in years if (p := cfg.ledger_path_for(y)).exists()}
    preset = preset_for(prof.home_country)  # home-country banks, airlines ... on top of the generic signals
    rules = signal_rules(preset)
    system = [{"type": "text", "cache_control": {"type": "ephemeral"},
               "text": SYSTEM_TEMPLATE.format(rules=rulebook_text(), legend=legend(rules), catalog=catalog_text(),
                                              max_q=MAX_QUESTIONS)}]
    advice: dict = {}
    for rnd in range(1, rounds + 1):
        rows = year_rows(prof, years, today)
        analysis = analyse(txns, years, ledgers, rules)
        out(f"\nAnalysing {years[0]}–{years[-1]} (round {rnd}) …")
        advice = llm.structured(
            system=system,
            content=[{"type": "text", "text": build_context(today=today, years=years, prof=prof, rows=rows,
                                                            analysis=analysis, ledgers=ledgers, preset=preset)}],
            tool_name="record_advice",
            description="Record savings, obligations, challenged items, the per-year plan and the questions to ask.",
            schema=ADVICE_SCHEMA, model=cfg.llm.advise_model, max_tokens=16000)
        advice = sanitize(advice, years, prof)
        path = write_advice(cfg.work_root, advice, rows, analysis, today=today, rnd=rnd)
        out(f"Advice: {path}  ({len(advice['opportunities'])} opportunities, {len(advice['obligations'])} "
            f"obligations, {len(advice['challenges'])} challenged items, {len(advice['questions'])} questions)")
        if not ask or not advice["questions"]:
            break
        n = ask_questions(advice["questions"], prof, ledgers, cfg, inp=inp, out=out, save=save)
        if n == 0:
            break
        if rnd == rounds:
            write_advice(cfg.work_root, advice, rows, analysis, today=today, rnd=rnd, pending=n)
            break
        out("\nRe-analysing with your answers …")
    save()
    return advice
