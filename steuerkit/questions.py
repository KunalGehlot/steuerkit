"""Open questions: match them against saved answers, group near-duplicates, consolidate at ingest.

Ingest produces questions per document ("<file>: <question>"), so the same question comes back many
times. Answers live in `work/<year>/question-answers.yaml` (a list of {q, status: answered|skip, a});
a resolved question is stored in the ledger as `answered_questions` and never asked or re-added again.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

import yaml

from steuerkit.ingest.cache import Cache
from steuerkit.ledger import AnsweredQuestion, Ledger

ANSWERS_FILE = "question-answers.yaml"
SIMILARITY = 0.8

CONSOLIDATE_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {"type": "string"}}},
    "required": ["questions"],
}
CONSOLIDATE_SYSTEM = """You tidy the open questions of a German income-tax return before the user is asked.
You get a numbered list of questions (each may start with "<file>: "), the user's profile, facts the user stated, facts the user confirmed and questions already answered.
Return the list of questions that still need an answer:
- merge duplicates and near-duplicates (same thing asked for several files) into ONE entry;
- drop a question that the profile, the user's facts, the confirmed facts or the answered questions already answer;
- do not invent or reword: every returned entry must be copied verbatim from the input list (for a merged group, pick the clearest one);
- when in doubt keep the question."""


def strip_prefix(q: str) -> str:
    """'monitor.pdf: Wie hoch ...?' -> 'Wie hoch ...?'"""
    m = re.match(r"^[^:\n]{1,120}\.[A-Za-z0-9]{2,5}:\s+(.*)$", q.strip(), flags=re.S)
    return m.group(1) if m else q.strip()


def normalize(q: str) -> str:
    return " ".join(q.casefold().split())


def _core(q: str) -> str:
    return normalize(strip_prefix(q))


# ---------------------------------------------------------------- answers file
def load_answers(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if isinstance(data, dict):
        data = data.get("answers", [])
    out = []
    for e in data:
        if isinstance(e, dict) and e.get("q"):
            status = str(e.get("status") or ("answered" if e.get("a") else "skip")).lower()
            out.append({"q": str(e["q"]), "status": "skip" if status == "skip" else "answered",
                        "a": "" if e.get("a") is None else str(e["a"])})
    return out


def find_answer(q: str, answers: list[dict]) -> dict | None:
    """Exact text first, then normalized whitespace/case, then the same without the '<file>: ' prefix."""
    for e in answers:
        if e["q"] == q:
            return e
    for e in answers:
        if normalize(e["q"]) == normalize(q):
            return e
    for e in answers:
        if _core(e["q"]) == _core(q):
            return e
    return None


def record(ledger: Ledger, q: str, a: str, status: str, source: str) -> None:
    if any(x.q == q for x in ledger.answered_questions):
        return
    ledger.answered_questions.append(AnsweredQuestion(q=q, a=a, status=status, source=source))


def resolve_from_file(ledger: Ledger, answers: list[dict]) -> int:
    """Resolve every open question that the answers file covers; returns how many."""
    still, n = [], 0
    for q in ledger.open_questions:
        e = find_answer(q, answers)
        if e is None:
            still.append(q)
            continue
        record(ledger, q, e["a"], e["status"], ANSWERS_FILE)
        n += 1
    ledger.open_questions = still
    return n


def is_answered(q: str, ledger: Ledger) -> bool:
    """Already answered in the ledger (review or file), or as a user 'answer' fact. Prefix-insensitive."""
    cores = {_core(x.q) for x in ledger.answered_questions}
    cores |= {_core(f.label) for f in ledger.facts if f.origin == "user" and f.field == "answer"}
    return q in {x.q for x in ledger.answered_questions} or _core(q) in cores


# ---------------------------------------------------------------- grouping
def group_questions(questions: list[str]) -> list[list[str]]:
    """Near-duplicates together (same text without the file prefix, or difflib ratio >= 0.8), order kept."""
    groups: list[list[str]] = []
    cores: list[str] = []
    for q in questions:
        c = _core(q)
        for i, gc in enumerate(cores):
            if c == gc or difflib.SequenceMatcher(None, c, gc).ratio() >= SIMILARITY:
                groups[i].append(q)
                break
        else:
            groups.append([q])
            cores.append(c)
    return groups


# ---------------------------------------------------------------- consolidation at ingest
def dedupe_exact(questions: list[str]) -> list[str]:
    return list(dict.fromkeys(questions))


def consolidate(questions: list[str], *, llm: Any, model: str, cache: Any, profile_text: str, user_facts: list[str],
                confirmed: list[str], answered: list[str]) -> list[str]:
    """One structured call that dedupes and drops answered questions. Input is sorted so the cache key is stable."""
    qs = sorted(dedupe_exact(questions))
    if not qs:
        return []
    body = "\n".join([
        "Profile:\n" + (profile_text or "(none)"),
        "User facts:\n" + ("\n".join(sorted(user_facts)) or "(none)"),
        "Confirmed facts:\n" + ("\n".join(sorted(confirmed)) or "(none)"),
        "Answered questions:\n" + ("\n".join(sorted(answered)) or "(none)"),
        "Questions:\n" + "\n".join(f"{i + 1}. {q}" for i, q in enumerate(qs)),
    ])
    key = Cache.key("consolidate-questions-v1", model, body)
    cached = cache.get(key)
    if cached is None:
        out = llm.structured(system=CONSOLIDATE_SYSTEM, content=[{"type": "text", "text": body}],
                             tool_name="consolidate_questions",
                             description="Return the deduplicated questions that still need an answer.",
                             schema=CONSOLIDATE_SCHEMA, model=model)
        cached = [q for q in out.get("questions", []) if isinstance(q, str)]
        cache.put(key, cached)
    allowed = set(qs)
    return dedupe_exact([q for q in cached if q in allowed])  # never an invented or reworded question

