from pathlib import Path

from fakes import FakeStructuredLLM

from steuerkit.config import Config, UserFact
from steuerkit.ingest.pipeline import run_ingest
from steuerkit.ledger import Ledger
from steuerkit.review import interactive_review

ING = """Buchung;Valuta;Auftraggeber/Empfänger;Buchungstext;Verwendungszweck;Saldo;Währung;Betrag;Währung
14.03.2025;14.03.2025;Cyberport GmbH;Lastschrift;Rechnung 4711 Monitor;5.000,00;EUR;-399,00;EUR
20.03.2025;20.03.2025;Thalia;Kartenzahlung;Fachbuch;4.950,00;EUR;-49,90;EUR
05.01.2024;05.01.2024;Old;Lastschrift;last year;1,00;EUR;-10,00;EUR
"""


def blank_pdf(path: Path) -> None:
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    w.add_metadata({"/Title": path.name})
    with path.open("wb") as fh:
        w.write(fh)


def doc_handler(content):
    name = content[-1]["text"]
    assert content[0]["type"] == "document"
    if "lstb" in name:
        return {"doc_type": "Lohnsteuerbescheinigung", "issuer": "Muster GmbH", "tax_year": 2025, "relevant": True,
                "facts": [
                    {"field": "gross_wage", "category": "employment", "label": "Bruttoarbeitslohn",
                     "value": "14.250,00", "unit": "EUR", "page": 1, "locator": "Zeile 3",
                     "quote": "3. Bruttoarbeitslohn 14250,00", "confidence": 0.97},
                    {"field": "income_tax_withheld", "category": "employment", "label": "Lohnsteuer",
                     "value": 2101.33, "unit": "EUR", "page": 1, "locator": "Zeile 4",
                     "quote": "4. Lohnsteuer 2101,33", "confidence": 0.96}],
                "open_questions": []}
    return {"doc_type": "Rechnung", "issuer": "Cyberport", "tax_year": 2025, "relevant": True,
            "facts": [{"field": "work_equipment", "category": "work_expenses", "label": "Dell Monitor",
                       "value": 399.0, "unit": "EUR", "date": "2025-03-12", "page": 1,
                       "quote": "Gesamt 399,00 EUR", "confidence": 0.8}],
            "open_questions": ["Wie hoch ist der berufliche Nutzungsanteil des Monitors?"]}


def stmt_handler(content):
    body = content[0]["text"]
    assert "last year" not in body  # only the tax year is classified
    return {"candidates": [
        {"ref": "s1:r2", "category": "work_expenses", "field": "work_equipment", "label": "Monitor",
         "reason": "electronics retailer", "confidence": 0.7, "needs_receipt": True},
        {"ref": "s1:r3", "category": "work_expenses", "field": "professional_literature", "label": "Fachbuch",
         "reason": "technical book", "confidence": 0.8, "needs_receipt": False}]}


def setup(tmp_path: Path) -> Config:
    (tmp_path / "input/2025/documents").mkdir(parents=True)
    (tmp_path / "input/2025/statements").mkdir(parents=True)
    blank_pdf(tmp_path / "input/2025/documents/lstb_2025.pdf")
    blank_pdf(tmp_path / "input/2025/documents/monitor.pdf")
    (tmp_path / "input/2025/statements/ing.csv").write_text(ING, encoding="utf-8")
    cfg = Config(base_dir=tmp_path)
    cfg.user_facts = [UserFact(field="home_office_days", category="work_expenses", value=120),
                      UserFact(field="office_days", category="work_expenses", value=None)]
    return cfg


def consolidate_handler(content):
    lines = content[0]["text"].split("Questions:\n")[1].splitlines()
    return {"questions": [ln.split(". ", 1)[1] for ln in lines]}


def llm():
    return FakeStructuredLLM({"record_document_facts": doc_handler, "record_candidates": stmt_handler,
                              "consolidate_questions": consolidate_handler})


def test_ingest_builds_ledger_links_receipts_and_keeps_review_decisions(tmp_path):
    cfg = setup(tmp_path)
    led = run_ingest(cfg, llm(), log=lambda s: None)

    by_field = {f.field: f for f in led.facts}
    gross = by_field["gross_wage"]
    assert gross.value == 14250.0 and gross.sources[0].locator == "Zeile 3" and gross.status == "proposed"
    assert gross.sources[0].file == "input/2025/documents/lstb_2025.pdf"
    # bank booking for the monitor merged into the receipt; the book stays a candidate
    stmt = [f for f in led.facts if f.origin == "statement"]
    monitor_bank = next(f for f in stmt if f.label == "Monitor")
    book = next(f for f in stmt if f.field == "professional_literature")
    receipt = next(f for f in led.facts if f.label == "Dell Monitor")
    assert monitor_bank.status == "merged" and monitor_bank.id in receipt.linked
    assert book.status == "proposed" and book.value == 49.9
    # config answers: set ones are confirmed, null ones skipped
    user = [f for f in led.facts if f.origin == "user"]
    assert [(f.field, f.value, f.status) for f in user] == [("home_office_days", 120, "confirmed")]
    assert led.open_questions == ["monitor.pdf: Wie hoch ist der berufliche Nutzungsanteil des Monitors?"]
    assert (tmp_path / "work/2025/review.md").read_text().count("| D00") == 3

    # review: bulk-confirm the LStB lines, reject the book, edit the monitor, answer the open question
    answers = iter(["y",          # bulk confirm 2 high-confidence document facts
                    "e", "389",   # monitor receipt: edit value (e.g. shipping excluded)
                    "n",          # book from the bank statement: reject
                    "100 %"])     # open question
    saved = []
    interactive_review(led, lambda: (led.save(cfg.ledger_path), saved.append(1)), inp=lambda _: next(answers),
                       out=lambda s: None)
    assert gross.status == "confirmed"
    assert receipt.value == 389.0 and receipt.status == "confirmed"
    assert book.status == "rejected"
    assert led.open_questions == []
    assert any(f.field == "answer" and f.value == "100 %" for f in led.facts)

    # re-run ingest: nothing reviewed is lost, ids stay stable, no duplicates
    ids_before = {f.id: (f.status, f.value) for f in led.facts}
    cache_calls = llm()
    led2 = run_ingest(cfg, cache_calls, log=lambda s: None)
    assert cache_calls.calls == []  # everything came from the cache
    assert {f.id: (f.status, f.value) for f in led2.facts} == ids_before
    assert led2.open_questions == []


def test_fresh_ingest_starts_over(tmp_path):
    cfg = setup(tmp_path)
    led = run_ingest(cfg, llm(), log=lambda s: None)
    for f in led.facts:
        f.status = "confirmed"
    led.save(cfg.ledger_path)
    led2 = run_ingest(cfg, llm(), fresh=True, log=lambda s: None)
    assert any(f.status == "proposed" for f in led2.facts)
    assert Ledger.load(cfg.ledger_path).facts[0].status in ("proposed", "confirmed")


def test_identical_files_are_ingested_once(tmp_path):
    cfg = setup(tmp_path)
    copy = tmp_path / "input/2025/documents/monitor_copy.pdf"
    copy.write_bytes((tmp_path / "input/2025/documents/monitor.pdf").read_bytes())
    logs = []
    led = run_ingest(cfg, llm(), log=logs.append)
    assert sum(1 for f in led.facts if f.label == "Dell Monitor") == 1
    assert any("identical to monitor.pdf" in line for line in logs)


def test_user_fact_year_scoping(tmp_path):
    cfg = setup(tmp_path)
    cfg.user_facts = [UserFact(field="home_office_days", category="work_expenses", value=120, year=2025),
                      UserFact(field="office_days", category="work_expenses", value=80, year=2024),
                      UserFact(field="commute_distance_km", category="work_expenses", value=15)]
    led = run_ingest(cfg, llm(), log=lambda s: None)
    user = {f.field for f in led.facts if f.origin == "user"}
    assert user == {"home_office_days", "commute_distance_km"}


def test_user_fact_year_survives_reingest_and_review(tmp_path):
    cfg = setup(tmp_path)
    cfg.user_facts = [UserFact(field="home_office_days", category="work_expenses", value=120, year=2025)]
    led = run_ingest(cfg, llm(), log=lambda s: None)
    book = next(f for f in led.facts if f.field == "professional_literature")
    book.status = "rejected"
    led.save(cfg.ledger_path)
    led2 = run_ingest(cfg, llm(), log=lambda s: None)
    assert next(f for f in led2.facts if f.field == "professional_literature").status == "rejected"
    assert [f.value for f in led2.facts if f.origin == "user"] == [120]


def test_user_facts_same_field_different_labels(tmp_path):
    from steuerkit.config import Config, UserFact
    from steuerkit.ingest.pipeline import apply_user_facts
    from steuerkit.ledger import Ledger
    cfg = Config(tax_year=2023, user_facts=[
        UserFact(field="foreign_employment_income", label="Salary", value=1.0, year=2023),
        UserFact(field="foreign_employment_income", label="Freelance", value=2.0, year=2023)])
    led = Ledger(tax_year=2023)
    apply_user_facts(led, cfg)
    apply_user_facts(led, cfg)
    assert sorted(f.value for f in led.facts) == [1.0, 2.0]


def test_user_facts_same_label_different_years():
    from steuerkit.config import Config, UserFact
    from steuerkit.ingest.pipeline import apply_user_facts
    from steuerkit.ledger import Ledger
    facts = [UserFact(field="commute_distance_km", label="Distance", value=6, year=2023),
             UserFact(field="commute_distance_km", label="Distance", value=9, year=2024)]
    for year, want in ((2023, 6), (2024, 9)):
        led = Ledger(tax_year=year)
        cfg = Config(tax_year=year, user_facts=facts)
        apply_user_facts(led, cfg)
        apply_user_facts(led, cfg)
        assert [f.value for f in led.facts] == [want]
