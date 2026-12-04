"""ingest: documents + statements + your config answers -> work/<year>/ledger.json + work/<year>/review.md
(then: review -> intake -> estimate -> package for any frontend).

Re-running ingest keeps everything you already reviewed: facts are matched to the previous ledger
by fingerprint (see identity.py), and matches keep their old id, status and (edited) value. A ledger
written before fingerprints existed is matched by source/date/value once and then upgraded. Ids are
never moved to another booking and never reused.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable

from steuerkit.config import Config
from steuerkit.ingest.cache import Cache
from steuerkit.ingest.catalog import default_category, default_label, default_unit
from steuerkit.ingest.documents import DOC_EXT, extract_document
from steuerkit.ingest.parallel import parallel_map
from steuerkit.ingest.statements import classify_transactions, load_statements
from steuerkit.ledger import Fact, Ledger, Source
from steuerkit.questions import consolidate, is_answered
from steuerkit.review import write_review_md


def _key(f: Fact) -> tuple:
    s = f.sources[0] if f.sources else Source(file="")
    return (f.origin, f.field, f.unit, s.file, s.page, s.locator, f.label if f.origin == "document" else "", s.quote)


def _loose_key(f: Fact) -> tuple:
    """(origin, source file, date, value, unit): how a ledger without fingerprints is matched."""
    s = f.sources[0] if f.sources else Source(file="")
    v = f"{float(f.value):.2f}" if isinstance(f.value, (int, float)) and not isinstance(f.value, bool) else str(f.value)
    return (f.origin, s.file, f.date, v, f.unit)


def match_previous(old: Ledger, new_facts: list[Fact]) -> dict[int, Fact]:
    """index in new_facts -> the previous ledger fact it continues (keeps id, status, edited value)."""
    claimed: set[str] = set()
    found: dict[int, Fact] = {}
    by_fp: dict[str, Fact] = {}
    legacy: list[Fact] = []  # facts from before fingerprints
    for f in old.facts:
        if f.origin == "user":
            continue
        if f.fingerprint:
            by_fp.setdefault(f.fingerprint, f)
        else:
            legacy.append(f)
    for i, f in enumerate(new_facts):
        prev = by_fp.get(f.fingerprint or "")
        if prev is not None and prev.id not in claimed:
            found[i] = prev
            claimed.add(prev.id)
    for keyfn in (_key, _loose_key):  # exact first, so the loose match cannot take another fact's partner
        pool: dict[tuple, list[Fact]] = {}
        for p in legacy:
            if p.id not in claimed:
                pool.setdefault(keyfn(p), []).append(p)
        for i, f in enumerate(new_facts):
            if i in found:
                continue
            cands = [p for p in pool.get(keyfn(f), []) if p.id not in claimed]
            if cands:
                found[i] = cands[0]
                claimed.add(cands[0].id)
    return found


def _rel(path: Path, base: Path) -> str:
    try:
        return str(path.resolve().relative_to(base.resolve()))
    except ValueError:
        return path.name


def link_duplicates(ledger: Ledger, days: int = 21) -> int:
    """A bank booking that matches a receipt (same amount, close date) is merged into the receipt."""
    docs = [f for f in ledger.facts if f.origin == "document" and isinstance(f.value, (int, float))
            and f.unit == "EUR" and f.status != "rejected"]
    merged = 0
    for s in ledger.facts:
        if s.origin != "statement" or s.status != "proposed" or not isinstance(s.value, (int, float)):
            continue
        for d in docs:
            if s.unit != d.unit:  # 48250 INR is not the same payment as 48250 EUR
                continue
            if abs(abs(float(d.value)) - abs(float(s.value))) > 0.01:
                continue
            if d.date and s.date:
                if abs((date.fromisoformat(d.date) - date.fromisoformat(s.date)).days) > days:
                    continue
            elif d.category != s.category:
                continue
            s.status = "merged"
            s.notes = f"{s.notes + ' — ' if s.notes else ''}same payment as {d.id} (receipt)"
            if s.id not in d.linked:
                d.linked.append(s.id)
            merged += 1
            break
    return merged


def apply_user_facts(ledger: Ledger, cfg: Config) -> None:
    active: set[str] = set()
    for uf in cfg.user_facts:
        if uf.value is not None and (uf.year is None or uf.year == cfg.tax_year):
            active.add(f"user_facts.{uf.field}" + (f".{uf.label}" if uf.label else "")
                       + (f"@{uf.year}" if uf.year is not None else ""))
    # config facts whose entry is gone or no longer applies (also old locator formats) are dropped
    for f in [f for f in ledger.facts if f.origin == "user" and f.sources
              and f.sources[0].file == "config.yaml" and f.sources[0].locator not in active]:
        ledger.facts.remove(f)
    for uf in cfg.user_facts:
        # Several entries may share a field (e.g. two foreign incomes): the label tells them apart.
        locator = (f"user_facts.{uf.field}" + (f".{uf.label}" if uf.label else "")
                   + (f"@{uf.year}" if uf.year is not None else ""))
        existing = next((f for f in ledger.facts if f.origin == "user" and f.field == uf.field
                         and f.sources and f.sources[0].file == "config.yaml"
                         and f.sources[0].locator == locator), None)
        if uf.value is None or (uf.year is not None and uf.year != cfg.tax_year):
            if existing:  # answer removed from config -> drop it
                ledger.facts.remove(existing)
            continue
        if existing:
            existing.value = uf.value
            existing.status = "confirmed"
            continue
        ledger.add(Fact(
            category=uf.category if uf.category != "other" else default_category(uf.field),
            field=uf.field,
            label=uf.label or default_label(uf.field),
            value=uf.value,
            unit=uf.unit or default_unit(uf.field),
            tax_year=cfg.tax_year,
            sources=[Source(file="config.yaml", locator=locator)],
            origin="user",
            confidence=1.0,
            status="confirmed",
            notes=uf.note,
        ))


def _open_questions(questions: list[str], ledger: Ledger, cfg: Config, llm: Any, cache: Cache, profile: Any,
                    log: Callable[[str], None]) -> list[str]:
    """New questions minus those already answered, then one consolidating model call (exact dedupe if it fails)."""
    fresh = [q for q in dict.fromkeys(questions) if not is_answered(q, ledger)]
    if not fresh:
        return []
    user = [f.one_line() for f in ledger.facts if f.origin == "user" and f.status == "confirmed"
            and f.field != "answer"]
    confirmed = [f.one_line() for f in ledger.confirmed() if f.id not in {x.split()[0] for x in user}]
    answered = [f"{x.q} -> {x.a}" for x in ledger.answered_questions]
    try:
        kept = consolidate(fresh, llm=llm, model=cfg.llm.extract_model, cache=cache, profile_text=profile.render(),
                           user_facts=user, confirmed=confirmed, answered=answered)
    except Exception as e:  # tidying must never stop an ingest
        log(f"  ! could not consolidate questions ({e}); only exact duplicates removed")
        return fresh
    if len(kept) < len(fresh):
        log(f"  {len(fresh)} question(s) consolidated to {len(kept)}")
    return kept


def run_ingest(cfg: Config, llm: Any, *, fresh: bool = False, log: Callable[[str], None] = print) -> Ledger:
    from steuerkit.advise.profile import load_profile  # local import: advise depends on ingest

    work = cfg.work_dir
    work.mkdir(parents=True, exist_ok=True)
    cache = Cache(cfg.work_root / "cache")
    profile = load_profile(cfg)
    context = profile.context_for_year(cfg.tax_year)
    log(f"Tax year {cfg.tax_year} — {context}")
    old = Ledger.load(cfg.ledger_path) if (cfg.ledger_path.exists() and not fresh) else None

    new_facts: list[Fact] = []
    questions: list[str] = []

    docs_dir = cfg.documents_dir
    doc_files = sorted(p for p in docs_dir.glob("**/*") if p.is_file() and p.suffix.lower() in DOC_EXT)
    log(f"Documents: {len(doc_files)} file(s) in {docs_dir}")
    seen: dict[str, str] = {}
    unique: list[Path] = []
    for path in doc_files:
        digest = Cache.key(path.read_bytes())
        if digest in seen:  # same file saved twice would double-count a deduction
            log(f"  = {path.name} is identical to {seen[digest]}; skipped")
            continue
        seen[digest] = path.name
        unique.append(path)

    finished = 0

    def report(i: int, ex: Any, err: Exception | None) -> None:
        nonlocal finished
        finished += 1
        name = unique[i].name
        if err is not None:
            log(f"  [{finished}/{len(unique)}] ! {name}: {err}")
        else:
            log(f"  [{finished}/{len(unique)}] {name}: {ex.doc_type or 'document'} — {len(ex.facts)} fact(s)")

    results = parallel_map(
        lambda p: extract_document(p, llm, tax_year=cfg.tax_year, cache=cache, rel=_rel(p, cfg.base_dir),
                                   context=context),
        unique, cfg.llm.max_parallel, report)
    for path, (ex, err) in zip(unique, results, strict=True):  # merge in file order, whatever order they finished in
        if err is not None:
            questions.append(f"{path.name}: could not be read ({err}); enter its values by hand")
            continue
        new_facts.extend(ex.facts)
        questions.extend(f"{path.name}: {q}" for q in ex.questions)

    log(f"Statements in {cfg.statements_dir}")
    txns = load_statements(cfg.statements_dir, base=cfg.base_dir, llm=llm, cache=cache, log=log,
                          workers=cfg.llm.max_parallel)
    in_year = [t for t in txns if t.date and t.date.year == cfg.tax_year]
    if txns:
        log(f"  {len(in_year)} of {len(txns)} transactions fall in {cfg.tax_year}; classifying")
    new_facts.extend(classify_transactions(in_year, llm, tax_year=cfg.tax_year, cache=cache, context=context,
                                           workers=cfg.llm.max_parallel))

    ledger = Ledger(tax_year=cfg.tax_year)
    if old:
        ledger.inherit_ids(old)  # ids already issued stay with their fingerprints and are never reused
    previous = match_previous(old, new_facts) if old else {}
    fresh_facts: list[Fact] = []
    # 1) facts you already reviewed keep their id, status and (edited) value
    for i, f in enumerate(new_facts):
        prev = previous.get(i)
        if prev is not None:
            prev.fingerprint = f.fingerprint or prev.fingerprint
            prev.sources = f.sources or prev.sources  # the booking may sit on another row/page now
            ledger.adopt(prev)
        else:
            fresh_facts.append(f)
    # 2) answers you gave in review or advise, and config answers
    if old:
        for f in old.facts:
            if f.origin == "user":
                ledger.adopt(f)
        kept = {f.id for f in ledger.facts}
        for f in old.facts:
            if f.id not in kept:  # its booking or document fact is gone: drop it, say so, keep its id retired
                log(f"  - dropped {f.id} ({f.field} {f.display_value()} \"{f.label}\", was {f.status}): "
                    "no longer found in the sources")
    # 3) everything new gets the next free id (or the id its fingerprint had before)
    for f in fresh_facts:
        ledger.add(f)

    apply_user_facts(ledger, cfg)
    merged = link_duplicates(ledger)
    if old:
        ledger.answered_questions = list(old.answered_questions)  # answered once, never asked or re-added
    ledger.open_questions = _open_questions(questions, ledger, cfg, llm, cache, profile, log)

    ledger.save(cfg.ledger_path)
    write_review_md(ledger, work / "review.md")
    log(f"Ledger: {len(ledger.facts)} facts ({len(ledger.proposed())} to review, {merged} bank bookings "
        f"matched to receipts), {len(ledger.open_questions)} open question(s)")
    log(f"  {cfg.ledger_path}\n  {work / 'review.md'}")
    return ledger
