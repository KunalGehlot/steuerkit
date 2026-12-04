"""Country presets: matching, generic fallback, signal-rule composition, bank -> currency, advisor context."""
import re
from dataclasses import fields
from datetime import date

import pytest
from fakes import FakeStructuredLLM

from steuerkit.advise.advisor import run_advise
from steuerkit.advise.profile import Profile, save_profile
from steuerkit.advise.signals import PRESET_FIELDS, SIGNAL_RULES, detect, signal_rules
from steuerkit.config import Config
from steuerkit.countries import PRESETS, CountryPreset, bank_currency_rules, preset_for
from steuerkit.ingest.statements import BANK_CURRENCY, Txn, detect_currency, load_tabular

INDIA = preset_for("IN")


def txn(ref: str, amount: float, counterparty: str, purpose: str = "", currency: str = "EUR") -> Txn:
    return Txn(ref=ref, file="bank.csv", row=1, date=date(2024, 5, 3), amount=amount, counterparty=counterparty,
               purpose=purpose, currency=currency)


def rule_ids(txns, rules=None) -> set[tuple[str, str]]:
    return {(h.rule.id, h.txn.ref) for h in detect(txns, rules)}


# ------------------------------------------------------------------ matching
@pytest.mark.parametrize("value", ["IN", "in", "India", " INDIA ", "india", "Bharat", "Republic of India"])
def test_preset_matches_code_name_and_alias_case_insensitively(value):
    assert preset_for(value) is INDIA and INDIA.code == "IN" and INDIA.currency == "INR"


@pytest.mark.parametrize("value", [None, "", "   ", "Brazil", "BR", "Indonesia", "Indiana", "Ind", "British India"])
def test_unknown_or_unset_home_country_has_no_preset(value):
    assert preset_for(value) is None


def test_presets_are_well_formed():
    assert [p.code for p in PRESETS] == ["IN"]  # one preset; others are added with checked facts only
    for p in PRESETS:
        assert re.fullmatch(r"[A-Z]{2}", p.code) and re.fullmatch(r"[A-Z]{3}", p.currency)
        assert p.names and all(n == n.lower() for n in p.names)
        for f in ("bank_patterns", "bank_currency_patterns", "airline_patterns", "broker_patterns",
                  "lender_patterns"):
            re.compile(getattr(p, f))
        assert p.support_country_group in (None, 1, 2, 3, 4)
    preset_fields = {f.name for f in fields(CountryPreset)}
    assert set(PRESET_FIELDS.values()) <= preset_fields


def test_preset_facts_text():
    text = INDIA.facts()
    assert "(IN)" in text and "INR" in text and "group 4" in text and "TDS" in text and "NRE" in text
    assert CountryPreset(code="XX", names=("exampleland",), currency="XXX").facts().startswith(
        "Home-country preset: Exampleland (XX)")


# ------------------------------------------------------------------ signal rules
def test_without_preset_only_generic_rules_apply():
    assert signal_rules(None) == SIGNAL_RULES
    ts = [txn("wise", -300.0, "Wise Europe", "To parents"),
          txn("bank", -300.0, "State Bank of India", "Transfer to parents"),
          txn("air", -620.0, "Air India", "Ticket"),
          txn("lh", -540.0, "Lufthansa", "Ticket"),
          txn("broker", 50.0, "Zerodha", "Payout"),
          txn("lender", -200.0, "Credila Financial", "Instalment")]
    ids = rule_ids(ts)
    assert ("transfer_abroad_out", "wise") in ids and ("flights", "lh") in ids
    assert not {ref for _, ref in ids} & {"bank", "air", "broker", "lender"}


def test_india_preset_adds_its_patterns_to_the_matching_rules_only():
    rules = signal_rules(INDIA)
    by_id = {r.id: r for r in rules}
    base = {r.id: r for r in SIGNAL_RULES}
    assert [r.id for r in rules] == [r.id for r in SIGNAL_RULES]
    changed = {rid for rid in by_id if by_id[rid] != base[rid]}
    assert changed == set(PRESET_FIELDS)
    assert all(by_id[rid].meaning == base[rid].meaning for rid in changed)

    ts = [txn("in", 25000.0, "HDFC Bank", "Transfer from family", "INR"),
          txn("out", -300.0, "State Bank of India", "Transfer to parents"),
          txn("air", -620.0, "Air India", "Ticket"),
          txn("broker", 50.0, "Zerodha", "Payout"),
          txn("lender", -200.0, "Credila Financial", "Instalment"),
          txn("wise", -300.0, "Wise Europe", "To parents")]
    ids = rule_ids(ts, rules)
    assert {("transfer_abroad_in", "in"), ("transfer_abroad_out", "out"), ("flights", "air"),
            ("foreign_broker", "broker"), ("study_loan", "lender"), ("transfer_abroad_out", "wise")} <= ids


def test_preset_pattern_does_not_swallow_generic_alternatives():
    p = CountryPreset(code="XX", names=("exampleland",), currency="XXX", bank_patterns=r"^beispielbank\b")
    rules = signal_rules(p)
    assert ("transfer_abroad_out", "w") in rule_ids([txn("w", -1.0, "Wise Europe")], rules)
    assert ("transfer_abroad_out", "b") in rule_ids([txn("b", -1.0, "beispielbank")], rules)


# ------------------------------------------------------------------ statement currency (all presets)
def test_bank_currency_uses_every_preset_regardless_of_profile(tmp_path):
    assert [c for _, c in BANK_CURRENCY] == [c for _, c in bank_currency_rules()] == ["INR"]
    assert detect_currency([], 0, {}, "HDFC_statement_2024.csv") == "INR"
    assert detect_currency([["IFSC: SBIN0000001"], ["Date", "Details", "Amount"]], 1, {}, "export.csv") == "INR"
    assert detect_currency([], 0, {}, "ing_girokonto_2024.csv") is None


def test_inr_bank_statement_is_read_as_inr(tmp_path):
    p = tmp_path / "icici_2024.csv"
    p.write_text("Date,Details,Debit,Credit\n01/06/2024,SALARY,,\"1,25,000.00\"\n", encoding="utf-8")
    assert [(t.amount, t.currency) for t in load_tabular(p, file=p.name, file_idx=1, llm=None)] == [
        (125000.0, "INR")]


# ------------------------------------------------------------------ advisor wiring
def _run(tmp_path, home_country):
    cfg = Config(base_dir=tmp_path)
    save_profile(cfg, Profile(arrived_in_germany="2022-03-21", home_country=home_country, jobs_complete=True))
    seen = {}

    def handler(content):
        seen["ctx"] = content[0]["text"]
        return {"summary": "s", "year_plan": [], "opportunities": [], "obligations": [], "challenges": [],
                "questions": []}

    ts = [txn("s1:r2", -300.0, "State Bank of India", "Transfer to parents")]
    run_advise(cfg, FakeStructuredLLM({"record_advice": handler}), ask=False, out=lambda s: None,
               today=date(2026, 11, 22), txns=ts)
    return seen["ctx"]


def test_advisor_uses_the_home_country_preset(tmp_path):
    ctx = _run(tmp_path, "India")
    assert "## Home country (preset facts)" in ctx and "group 4" in ctx
    assert "transfer_abroad_out: 1 bookings" in ctx


def test_advisor_without_preset_uses_generic_rules(tmp_path):
    ctx = _run(tmp_path, "Brazil")
    assert "preset facts" not in ctx and "group 4" not in ctx
    assert "transfer_abroad_out" not in ctx


def test_winter_semester_abbreviation_is_not_a_wise_transfer():
    ts = [txn("wise", -300.0, "Wise Europe SA", "To family"),
          txn("wise2", 250.0, "WISE", "From family"),
          txn("wise3", -250.0, "Max Mustermann", "WISE 1234567"),
          txn("wise4", -250.0, "Max Mustermann", "via wise 2024"),
          txn("sem", -312.0, "Beispiel-Hochschule", "Semesterbeitrag WiSe 2024/25"),
          txn("sem2", -312.0, "Beispiel-Hochschule", "Semesterbeitrag WiSe24/25")]
    hits = {(rule, ref) for rule, ref in rule_ids(ts) if rule.startswith("transfer_abroad")}
    assert hits == {("transfer_abroad_out", "wise"), ("transfer_abroad_in", "wise2"),
                    ("transfer_abroad_out", "wise3"), ("transfer_abroad_out", "wise4")}


def test_aps_is_a_university_signal_only_with_the_india_preset():
    ts = [txn("aps", -150.0, "APS Indien", "Gebühr")]
    assert ("university", "aps") not in rule_ids(ts)
    assert ("university", "aps") in rule_ids(ts, signal_rules(INDIA))
    assert INDIA.university_patterns and "rs" in INDIA.currency_aliases
