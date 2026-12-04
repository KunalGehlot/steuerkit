"""Foreign-currency statements: an INR booking must never become an EUR fact."""
from pathlib import Path

from fakes import FakeStructuredLLM
from test_ingest_review import blank_pdf

from steuerkit.advise.signals import counterparty_table, detect, summarize
from steuerkit.ingest.cache import NullCache
from steuerkit.ingest.documents import _to_fact
from steuerkit.ingest.pipeline import link_duplicates
from steuerkit.ingest.statements import (
    Txn,
    classify_transactions,
    detect_currency,
    load_pdf_statement,
    load_tabular,
)
from steuerkit.ledger import Fact, Ledger, Source
from steuerkit.numbers import norm_currency, parse_number
from steuerkit.review import interactive_review, write_review_md

CURRENCY_COLUMN = """Buchungstag;Empfänger;Verwendungszweck;Betrag;Währung
01.06.2025;Example Employer Pvt Ltd;Gehalt;48.250,00;INR
02.06.2025;Thalia;Buch;-20,00;EUR
03.06.2025;Wise;Transfer;-10,00;
"""
ICICI = """Transaction Date,Transaction Remarks,Withdrawal Amount (INR),Deposit Amount (INR)
01/06/2025,NEFT-SALARY ACME PVT LTD,,"48,250.00"
02/06/2025,UPI-SWIGGY,450.00,
"""
SBI_NO_HINT = """Date,Details,Debit,Credit
01/06/2025,SALARY,,"1,25,000.00"
"""


def write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def inr_txn() -> Txn:
    return Txn(ref="s1:t1", file="icici.pdf", row=None, date=None, amount=48250.0, counterparty="ACME PVT LTD",
               purpose="salary", currency="INR")


# ------------------------------------------------------------------ 1. every transaction has a currency
def test_csv_currency_column_decides_per_row_and_blank_falls_back(tmp_path):
    txns = load_tabular(write(tmp_path, "x.csv", CURRENCY_COLUMN), file="x.csv", file_idx=1, llm=None)
    assert [(t.amount, t.currency) for t in txns] == [(48250.0, "INR"), (-20.0, "EUR"), (-10.0, "EUR")]


def test_csv_currency_from_header_or_bank_name(tmp_path):
    t = load_tabular(write(tmp_path, "icici.csv", ICICI), file="icici.csv", file_idx=1, llm=None)
    assert [(x.amount, x.currency) for x in t] == [(48250.0, "INR"), (-450.0, "INR")]
    t = load_tabular(write(tmp_path, "SBI_2025.csv", SBI_NO_HINT), file="SBI_2025.csv", file_idx=2, llm=None)
    assert [(x.amount, x.currency) for x in t] == [(125000.0, "INR")]  # also lakh grouping 1,25,000.00


def test_german_csv_without_currency_column_stays_eur(tmp_path):
    text = "Buchungstag;Text;Empfänger;Soll;Haben\n01.06.2025;Spende;MSF;50,00;\n"
    assert load_tabular(write(tmp_path, "s.csv", text), file="s.csv", file_idx=1, llm=None)[0].currency == "EUR"


def test_pdf_statement_currency_from_model_statement_and_booking(tmp_path):
    pdf = tmp_path / "stmt.pdf"
    blank_pdf(pdf)
    llm = FakeStructuredLLM({"record_transactions": lambda c: {
        "currency": "inr",
        "transactions": [
            {"date": "2025-06-01", "amount": 48250, "counterparty": "ACME", "purpose": "salary", "page": 1},
            {"date": "2025-06-02", "amount": -20, "counterparty": "Wise", "purpose": "fee", "page": 1,
             "currency": "EUR"}]}})
    txns = load_pdf_statement(pdf, file="stmt.pdf", file_idx=1, llm=llm, cache=NullCache())
    assert [(t.amount, t.currency) for t in txns] == [(48250.0, "INR"), (-20.0, "EUR")]
    assert "currency" in llm.systems[0] and "INR" in llm.systems[0]


def test_pdf_without_currency_defaults_to_eur(tmp_path):
    pdf = tmp_path / "stmt.pdf"
    blank_pdf(pdf)
    llm = FakeStructuredLLM({"record_transactions": lambda c: {"transactions": [
        {"date": "2025-06-01", "amount": -5, "counterparty": "X", "purpose": "y", "page": 1}]}})
    assert load_pdf_statement(pdf, file="stmt.pdf", file_idx=1, llm=llm, cache=NullCache())[0].currency == "EUR"


# ------------------------------------------------------------------ 2. facts carry the real unit
def test_inr_booking_becomes_inr_fact_with_conversion_note():
    seen = {}

    def handler(content):
        seen["body"] = content[0]["text"]
        return {"candidates": [{"ref": "s1:t1", "category": "other", "field": "other", "label": "Gehalt",
                                "reason": "salary", "confidence": 0.5, "needs_receipt": False}]}

    llm = FakeStructuredLLM({"record_candidates": handler})
    [fact] = classify_transactions([inr_txn()], llm, tax_year=2025, cache=NullCache())
    assert (fact.value, fact.unit) == (48250.0, "INR")
    assert "conversion to EUR needed" in fact.notes and fact.foreign_currency() == "INR"
    assert "48250.00 INR" in seen["body"]  # the model sees the code too


def test_eur_booking_keeps_eur_and_plain_note():
    t = Txn(ref="s1:r2", file="a.csv", row=2, date=None, amount=-9.0, counterparty="x", purpose="y")
    llm = FakeStructuredLLM({"record_candidates": lambda c: {"candidates": [
        {"ref": "s1:r2", "category": "other", "field": "other", "label": "l", "reason": "r",
         "confidence": 0.5, "needs_receipt": False}]}})
    [fact] = classify_transactions([t], llm, tax_year=2025, cache=NullCache())
    assert fact.unit == "EUR" and fact.notes == "r"


def test_document_fact_keeps_its_currency_and_prompt_asks_for_it():
    from steuerkit.ingest.documents import SYSTEM_TEMPLATE

    assert "ISO code" in SYSTEM_TEMPLATE and "never label a foreign amount EUR" in SYSTEM_TEMPLATE
    f = _to_fact({"field": "other", "label": "Fee", "value": "1.250,00", "unit": "inr", "page": 1, "quote": "q",
                  "confidence": 0.9}, rel="a.pdf", page_offset=0, doc_year=2025, doc_type="Invoice", issuer="X")
    assert (f.value, f.unit) == (1250.0, "INR") and "conversion to EUR needed" in f.notes


def test_inr_fact_is_not_merged_into_an_eur_receipt():
    led = Ledger(tax_year=2025)
    led.add(Fact(origin="document", value=500.0, unit="EUR", date="2025-06-01", status="confirmed",
                 category="other"))
    led.add(Fact(origin="statement", value=500.0, unit="INR", date="2025-06-01", category="other"))
    assert link_duplicates(led) == 0


# ------------------------------------------------------------------ 3. review
def test_review_markdown_and_console_show_inr(tmp_path):
    led = Ledger(tax_year=2025)
    led.add(Fact(origin="statement", label="Gehalt", value=48250.0, unit="INR", category="other",
                 sources=[Source(file="icici.pdf")]))
    write_review_md(led, tmp_path / "review.md")
    md = (tmp_path / "review.md").read_text()
    assert "48250.00 INR" in md and "NOT EUR" in md
    out: list[str] = []
    interactive_review(led, lambda: None, inp=lambda p: "q", out=out.append)
    assert any("NOT EUR" in line for line in out) and any("48250.00 INR" in line for line in out)


def test_review_edit_of_inr_value_stays_numeric():
    led = Ledger(tax_year=2025)
    f = led.add(Fact(origin="statement", value=1.0, unit="INR", category="other"))
    answers = iter(["e", "1.000,50"])
    interactive_review(led, lambda: None, inp=lambda p: next(answers), out=lambda s: None)
    assert f.value == 1000.5


def test_bulk_confirm_skips_foreign_document_facts():
    led = Ledger(tax_year=2025)
    led.add(Fact(origin="document", value=10.0, unit="EUR", category="other", confidence=0.95))
    led.add(Fact(origin="document", value=900.0, unit="INR", category="other", confidence=0.95))
    asked: list[str] = []
    interactive_review(led, lambda: None, inp=lambda p: (asked.append(p), "q")[1], out=lambda s: None)
    assert "Confirm all 1 as shown" in asked[0]


# ------------------------------------------------------------------ 4. advise signals
def test_signals_never_add_inr_to_eur():
    def t(ref, amt, cur):
        from datetime import date
        return Txn(ref=ref, file="f", row=1, date=date(2025, 6, 1), amount=amt, counterparty="Employer",
                   purpose="Gehalt", currency=cur)

    txns = [t("a", 3000.0, "EUR"), t("b", 48250.0, "INR")]
    sal = [s for s in summarize(detect(txns)) if s.rule_id == "salary"]
    assert sorted((s.currency, s.total) for s in sal) == [("EUR", 3000.0), ("INR", 48250.0)]
    assert all(s.currency in s.line() for s in sal)
    rows = counterparty_table(txns, 2025)
    assert len(rows) == 2 and any("48250.00 INR" in r for r in rows) and any("3000.00 EUR" in r for r in rows)


def test_norm_currency_and_lakh_grouping():
    assert norm_currency("inr") == "INR" and norm_currency("€") == "EUR" and norm_currency("₹") == "INR"
    assert norm_currency("Gebucht", "EUR") == "EUR" and norm_currency(None) is None
    assert parse_number("1,25,000") == 125000.0


# ------------------------------------------------------------------ currency spellings
def test_rs_is_an_india_preset_alias_not_a_generic_symbol(monkeypatch):
    from steuerkit import countries

    assert norm_currency("Rs.") == "INR" and norm_currency("rs") == "INR" and norm_currency("₹") == "INR"
    monkeypatch.setattr(countries, "PRESETS", tuple(p for p in countries.PRESETS if p.code != "IN"))
    assert norm_currency("Rs.") is None and norm_currency("₹") == "INR"


def test_alias_claimed_by_two_presets_is_unknown(monkeypatch):
    from steuerkit import countries

    other = countries.CountryPreset(code="PK", names=("pakistan",), currency="PKR", currency_aliases=("rs", "rs."))
    monkeypatch.setattr(countries, "PRESETS", (*countries.PRESETS, other))
    assert norm_currency("Rs.") is None and norm_currency("Rs", "EUR") == "EUR"
    assert countries.currency_alias_map() == {}


def test_only_iso_codes_count_as_currency():
    assert norm_currency("der") is None and norm_currency("abc", "EUR") == "EUR" and norm_currency("usd") == "USD"


def test_header_in_der_kontowaehrung_is_not_a_currency():
    header = ["Buchungstag", "Empfänger", "Verwendungszweck", "Betrag in der Kontowährung"]
    assert detect_currency([header], 0, {"amount": [3]}, "konto.csv") is None
    header[3] = "Betrag in der Kontowährung in EUR"
    assert detect_currency([header], 0, {"amount": [3]}, "konto.csv") == "EUR"


def test_header_rs_in_brackets_reads_as_inr(tmp_path):
    text = "Date,Details,Debit (Rs.),Credit (Rs.)\n01/06/2025,SALARY,,\"1,25,000.00\"\n"
    t = load_tabular(write(tmp_path, "acct.csv", text), file="acct.csv", file_idx=1, llm=None)
    assert t[0].currency == "INR"
