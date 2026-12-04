import yaml
from fakes import FakeStructuredLLM

from steuerkit.ingest.cache import Cache
from steuerkit.ingest.pipeline import run_ingest
from steuerkit.ledger import Ledger
from steuerkit.questions import consolidate, find_answer, group_questions
from steuerkit.review import interactive_review
from test_ingest_review import blank_pdf, doc_handler, setup, stmt_handler

HOME = "Where did you live before moving to Germany?"


def ledger_with(qs):
    return Ledger(tax_year=2025, open_questions=list(qs))


def test_answers_file_resolves_exact_and_normalized_and_only_rest_is_asked(tmp_path):
    led = ledger_with([f"a.pdf: {HOME}", "b.pdf:   where did you LIVE before moving to germany?", "c.pdf: Arrival date?",
                       "d.pdf: Is the monitor private?"])
    path = tmp_path / "question-answers.yaml"
    path.write_text(yaml.safe_dump([
        {"q": f"a.pdf: {HOME}", "status": "answered", "a": "Musterstadt"},
        {"q": "b.pdf: where did you live before moving to germany?", "status": "answered", "a": "Musterstadt"},
        {"q": "c.pdf: Arrival date?", "status": "skip", "a": "not needed for 2025"}]))
    out, asked = [], []

    def inp(prompt):
        asked.append(prompt)
        return "no"

    interactive_review(led, lambda: None, inp=inp, out=out.append, answers_path=path)
    assert "3 questions resolved from question-answers.yaml" in out
    assert len(asked) == 1 and "monitor" in asked[0]
    assert led.open_questions == []
    by_q = {x.q: x for x in led.answered_questions}
    assert by_q["c.pdf: Arrival date?"].status == "skip" and by_q["c.pdf: Arrival date?"].a == "not needed for 2025"
    assert by_q[f"a.pdf: {HOME}"].source == "question-answers.yaml" and by_q[f"a.pdf: {HOME}"].a == "Musterstadt"
    # nothing left to ask on a second run
    asked.clear()
    interactive_review(led, lambda: None, inp=inp, out=out.append, answers_path=path)
    assert asked == []


def test_find_answer_matches_without_file_prefix():
    answers = [{"q": HOME, "status": "answered", "a": "x"}]
    assert find_answer(f"z.pdf: {HOME}", answers)["a"] == "x"
    assert find_answer("z.pdf: something else", answers) is None


def test_near_duplicates_are_asked_once_and_answer_applies_to_all():
    qs = [f"a.pdf: {HOME}", f"b.pdf: {HOME}", "c.pdf: Where did you live before moving to Germany??", "d.pdf: Arrival date in Germany?"]
    assert [len(g) for g in group_questions(qs)] == [3, 1]
    led = ledger_with(qs)
    asked = []
    answers = iter(["Musterstadt", ""])

    def inp(prompt):
        asked.append(prompt)
        return next(answers)

    interactive_review(led, lambda: None, inp=inp, out=lambda s: None)
    assert len(asked) == 2
    assert led.open_questions == ["d.pdf: Arrival date in Germany?"]
    assert [x.a for x in led.answered_questions] == ["Musterstadt"] * 3
    assert sum(1 for f in led.facts if f.field == "answer") == 1


def test_consolidate_is_cached_sorted_and_never_invents(tmp_path):
    calls = []

    def handler(content):
        calls.append(content[0]["text"])
        return {"questions": ["b.pdf: Q2?", "invented?"]}

    llm = FakeStructuredLLM({"consolidate_questions": handler})
    cache = Cache(tmp_path / "c")
    kw = dict(llm=llm, model="m", cache=cache, profile_text="p", user_facts=[], confirmed=[], answered=["x -> y"])
    out = consolidate(["b.pdf: Q2?", "a.pdf: Q1?", "b.pdf: Q2?"], **kw)
    assert out == ["b.pdf: Q2?"]
    assert "1. a.pdf: Q1?\n2. b.pdf: Q2?" in calls[0] and "x -> y" in calls[0]
    assert consolidate(["a.pdf: Q1?", "b.pdf: Q2?"], **kw) == ["b.pdf: Q2?"]
    assert len(calls) == 1  # second call came from the cache


def test_ingest_consolidates_and_reingest_does_not_readd_answered(tmp_path):
    cfg = setup(tmp_path)
    blank_pdf(tmp_path / "input/2025/documents/monitor2.pdf")
    seen = []

    def consolidate_handler(content):
        text = content[0]["text"]
        seen.append(text)
        lines = text.split("Questions:\n")[1].splitlines()
        return {"questions": [lines[0].split(". ", 1)[1]]}  # keeps one of the two

    def mk():
        return FakeStructuredLLM({"record_document_facts": doc_handler, "record_candidates": stmt_handler,
                                  "consolidate_questions": consolidate_handler})

    led = run_ingest(cfg, mk(), log=lambda s: None)
    assert len(led.open_questions) == 1
    # answer it, then re-ingest: not asked again, even though the documents still raise it
    interactive_review(led, lambda: led.save(cfg.ledger_path), inp=lambda p: "100 %" if "answer:" in p else "n",
                       out=lambda s: None)
    assert led.open_questions == [] and led.answered_questions
    led2 = run_ingest(cfg, mk(), log=lambda s: None)
    assert led2.open_questions == [] and led2.answered_questions == led.answered_questions
    # same question from a new file (prefix differs) is also treated as answered
    blank_pdf(tmp_path / "input/2025/documents/monitor3.pdf")
    assert run_ingest(cfg, mk(), log=lambda s: None).open_questions == []


def test_ingest_falls_back_to_exact_dedupe_without_consolidation(tmp_path):
    cfg = setup(tmp_path)
    llm = FakeStructuredLLM({"record_document_facts": doc_handler, "record_candidates": stmt_handler})
    led = run_ingest(cfg, llm, log=lambda s: None)
    assert led.open_questions == ["monitor.pdf: Wie hoch ist der berufliche Nutzungsanteil des Monitors?"]
