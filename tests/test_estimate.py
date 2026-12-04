"""Structural tests of steuerkit.estimate: no statutory literals, interface, rendering, missing law values."""
import ast
import dataclasses
from pathlib import Path

import pytest

from steuerkit import law
from steuerkit.estimate import Estimate, Flag, Step, compare_filing, estimate, render_markdown
from steuerkit.estimate.render import FOOTER
from steuerkit.model import TaxReturn

SRC = Path(__file__).resolve().parent.parent / "steuerkit" / "estimate"

ALLOWED = {0, 1, 2, 12, 100}
# Literals with no steuerkit.law key, each with its reason. Only identifiers (tax classes), never amounts or
# rates: every statutory figure comes from law.
DOCUMENTED: dict[tuple[str, int], str] = {
    ("core.py", 5): "tax class V (§ 46 Abs. 2 Nr. 3a EStG): an identifier on the wage-tax certificate, not an amount",
    ("core.py", 6): "tax class VI (§ 46 Abs. 2 Nr. 2 and 3a EStG): an identifier on the wage-tax certificate",
}


def _numeric_literals(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    subscripts = {id(n.slice) for n in ast.walk(tree)
                  if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant)}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and type(node.value) in (int, float)
                and id(node) not in subscripts):
            yield node.lineno, node.value


def test_no_statutory_numbers_in_estimate_sources():
    found = {}
    for path in sorted(SRC.glob("*.py")):
        for line, val in _numeric_literals(path):
            if val in ALLOWED:
                continue
            found.setdefault((path.name, val), []).append(line)
    unexpected = {k: v for k, v in found.items() if k not in DOCUMENTED}
    assert not unexpected, f"numeric literals that should come from steuerkit.law: {unexpected}"


def test_no_statutory_amounts_in_source_text():
    """Amounts also stay out of strings and comments (they would drift from the law data)."""
    import re
    suspicious = re.compile(r"(?<![\d§.])(?:1[ .]?230|1[ .]?260|4[ .]?500|0[.,]30|0[.,]38|1[ .]?000 €|801|"
                            r"66[.,]66|2[ .]?000 €)(?![\d])")
    hits = []
    for path in sorted(SRC.glob("*.py")):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if suspicious.search(line):
                hits.append(f"{path.name}:{i}: {line.strip()}")
    assert not hits, hits


def test_interface_fields():
    assert [f.name for f in dataclasses.fields(Step)] == ["label", "amount", "basis", "keys", "person"]
    assert [f.name for f in dataclasses.fields(Flag)] == ["level", "topic", "message", "basis"]
    assert [f.name for f in dataclasses.fields(Estimate)] == [
        "year", "filing", "steps", "income", "gde", "einkommen", "zve", "tariff_tax", "income_tax", "soli",
        "church_tax", "capital_tax", "withheld", "balance", "loss_carryforward", "child_allowance_used",
        "simplifications", "flags", "church_computed", "capital_church"]


def _single(year=2024, **person):
    return TaxReturn.model_validate({"year": year, "persons": [{"id": "A", **person}]})


def test_estimate_types_and_income_keys():
    est = estimate(_single(employments=[{"gross_wage": 40000, "wage_tax": 5000}]))
    assert set(est.income) == {"employment", "capital_personal", "business", "rental"}
    assert isinstance(est.zve, int) and isinstance(est.income_tax, int) and isinstance(est.tariff_tax, int)
    assert all(isinstance(s, Step) for s in est.steps)
    assert all(f.level in ("steuerberater", "check", "info") for f in est.flags)
    # every step that names law keys cites them
    for s in est.steps:
        for k in s.keys:
            assert law.has(k, 2024), k
        if s.keys:
            assert s.basis


def test_render_markdown_has_headline_steps_flags_and_footer():
    ret = TaxReturn.model_validate({
        "year": 2025, "filing": "joint", "land": "BE",
        "persons": [{"id": "A", "church_member": True, "employments": [{"gross_wage": 50000, "wage_tax": 6000}]},
                    {"id": "B", "employments": [{"gross_wage": 20000, "wage_tax": 1000}]}]})
    md = render_markdown(estimate(ret), compare_filing(ret))
    assert md.startswith("# Income tax estimate 2025 (joint assessment)")
    for part in ("Zu versteuerndes Einkommen", "## Computation", "| Step | Amount | Basis |",
                 "## Joint vs. separate assessment", "### Have a Steuerberater look at this", "## Simplifications"):
        assert part in md
    assert md.rstrip().endswith(FOOTER)
    assert FOOTER == ("Estimate only, computed from your inputs with the simplifications listed. Not tax advice. "
                      "The Finanzamt's assessment (Bescheid) is binding.")
    assert "recommend" not in md.replace("not a recommendation", "")


def test_compare_filing_needs_joint():
    with pytest.raises(ValueError):
        compare_filing(_single())


def test_flags_for_risky_areas():
    ret = TaxReturn.model_validate({
        "year": 2024, "land": "HE", "persons": [{
            "id": "A", "riester": 500, "foreign_exempt_income": 1000,
            "employments": [{"gross_wage": 40000}],
            "work_expenses": {"double_household": 3000},
            "businesses": [{"kind": "trade", "receipts": 20000, "expenses": 5000, "kleinunternehmer": False}],
            "rentals": [{"rent_income": 9000, "expenses": 4000}],
            "capital": {"foreign_income": 300, "foreign_tax_paid": 45}}]})
    est = estimate(ret)
    topics = {(f.level, f.topic) for f in est.flags}
    for want in [("steuerberater", "Rental income"), ("steuerberater", "VAT"), ("steuerberater", "Trade tax"),
                 ("check", "Business income"), ("check", "Double household"), ("steuerberater", "Double household"),
                 ("steuerberater", "Foreign capital income (Anlage KAP)"),
                 ("steuerberater", "Foreign income (Anlage N-AUS / AUS)"),
                 ("check", "Riester (§ 10a)"), ("info", "Not modelled")]:
        assert want in topics, want
    assert est.income["business"] == 15000 and est.income["rental"] == 5000


def test_top_zone_and_loss_flags():
    rich = estimate(_single(employments=[{"gross_wage": 400000}]))
    assert any(f.topic == "Top tax rate" for f in rich.flags)
    loss = estimate(_single(businesses=[{"receipts": 1000, "expenses": 5000}]))
    assert loss.loss_carryforward == 4000
    # the carry-back can use up the loss in years without tax: a decision to make before filing
    assert any(f.level == "check" and f.topic == "Loss carry-back" for f in loss.flags)
    assert any(f.level == "info" and f.topic == "Loss year" for f in loss.flags)


def test_missing_land_for_church_member_is_flagged():
    est = estimate(_single(church_member=True, employments=[{"gross_wage": 50000}]))
    assert est.church_tax == 0
    assert any(f.topic == "Church tax" and f.level == "check" for f in est.flags)


def test_not_verified_value_gives_a_flag_not_a_crash(monkeypatch):
    real = law.param

    def patched(key, year, *, on=None):
        if key in ("homeoffice_per_day", "kinderfreibetrag_per_parent"):
            raise law.NotVerified(key, year)
        return real(key, year, on=on)

    monkeypatch.setattr(law, "param", patched)
    ret = TaxReturn.model_validate({
        "year": 2024, "persons": [{"id": "A", "employments": [{"gross_wage": 40000}],
                                   "work_expenses": {"homeoffice_days": 200}}],
        "children": [{"birth_year": 2015}]})
    est = estimate(ret)
    missing = [f for f in est.flags if f.topic == "Value not verified"]
    assert {m.level for m in missing} == {"steuerberater"}
    assert any("homeoffice_per_day" in m.message for m in missing)
    assert any("kinderfreibetrag_per_parent" in m.message for m in missing)
    assert not any("Homeoffice" in s.label for s in est.steps)
    assert est.child_allowance_used is False
    assert est.zve > 0


def test_unverified_year_does_not_crash():
    est = estimate(_single(year=2021, employments=[{"gross_wage": 30000}]))
    assert est.income_tax == 0
    assert any(f.topic == "Value not verified" for f in est.flags)


def _rich_joint():
    return TaxReturn.model_validate({
        "year": 2025, "filing": "joint", "land": "BY",
        "persons": [
            {"id": "A", "church_member": True, "disability_degree": 50, "care_for_pflegegrad": 3, "ruerup": 1000,
             "first_education_costs": 2000, "loss_carryforward": 3000,
             "employments": [{"gross_wage": 70000, "wage_tax": 12000, "church_tax": 900, "pension_employee": 6500,
                              "pension_employer": 6500, "health_employee": 5000, "care_employee": 1200,
                              "unemployment_employee": 900, "tax_free_commute_benefits": 300}],
             "work_expenses": {"commute_days": 200, "commute_km": 25, "homeoffice_days": 40, "union_fees": 200},
             "wage_replacement": {"elterngeld": 4000},
             "capital": {"income_with_withholding": 3000, "share_gains": 500, "losses_shares": 200,
                         "losses_other": 100, "withheld_kest": 500, "withheld_soli": 27.5,
                         "foreign_income": 200, "foreign_tax_paid": 30}},
            {"id": "B", "private_health": 3000, "other_insurance": 400,
             "businesses": [{"receipts": 30000, "expenses": 8000}], "rentals": [{"rent_income": 6000, "expenses": 2000}]}],
        "children": [{"birth_year": 2012, "childcare_costs": 1000, "school_fees": 3000}, {"birth_year": 2004,
                                                                                        "in_education": True}],
        "household": {"minijob": 1000, "services": 800, "craftsmen_labour": 1500},
        "special": {"church_tax_paid": 100, "donations": 300, "party_donations": 2000},
        "extraordinary": {"illness_costs": 6000, "reimbursed": 500}})


def _sweep_keys():
    keys = set()
    est = estimate(_rich_joint())
    for s in est.steps:
        keys.update(s.keys)
    keys.update({"soli_rate", "soli_capital_income_rule", "abgeltungsteuer_rate", "kirchensteuer_rate_by",
                 "arbeitnehmer_pauschbetrag", "verlustvortrag_sockel_joint", "mindestbesteuerung_percent",
                 "kind_age_limit_basic", "kind_age_limit_education", "za_belastung_table", "soli_freigrenze_joint"})
    return sorted(keys)


@pytest.mark.parametrize("dropped", _sweep_keys())
def test_every_law_key_can_be_missing(monkeypatch, dropped):
    real = law.param

    def patched(key, year, *, on=None):
        if key == dropped:
            raise law.NotVerified(key, year)
        return real(key, year, on=on)

    monkeypatch.setattr(law, "param", patched)
    est = estimate(_rich_joint())
    assert any(f.topic == "Value not verified" and dropped in f.message for f in est.flags), dropped
    compare_filing(_rich_joint())
    render_markdown(est)


def test_unverified_tariff_year_is_not_shown_as_a_refund():
    est = estimate(_single(year=2021, employments=[{"gross_wage": 30000, "wage_tax": 4000}]))
    assert any(f.topic == "Tax not computed" for f in est.flags)
    md = render_markdown(est)
    assert "not computed" in md and "refund expected" not in md


def test_not_modelled_areas_are_one_info_flag():
    est = estimate(_single(employments=[{"gross_wage": 40000}]))
    assert not [f for f in est.flags if f.level == "steuerberater"]
    nm = [f for f in est.flags if f.topic == "Not modelled"]
    assert len(nm) == 1 and nm[0].level == "info"
    assert "Unterhalt" in nm[0].message and "Altersentlastungsbetrag" in nm[0].message
    assert "if this applies to you, have it checked" in nm[0].message


def test_estimator_reads_the_new_law_entries():
    """Tier boundary, union-dues rule, joint Sockelbetrag, § 32b and Sparer split come from law (cited)."""
    est23 = estimate(_single(year=2023, employments=[{"gross_wage": 50000}],
                             work_expenses={"commute_days": 10, "commute_km": 30}))
    commute = [s for s in est23.steps if s.label.startswith("Entfernungspauschale")][0]
    assert "entfernungspauschale_tier_km" in commute.keys
    assert f"first {law.value('entfernungspauschale_tier_km', 2023)} km" in commute.label
    est26 = estimate(_single(year=2026, employments=[{"gross_wage": 50000}],
                             work_expenses={"commute_days": 10, "commute_km": 30, "union_fees": 100}))
    assert "from the first km" in [s for s in est26.steps if s.label.startswith("Entfernungspauschale")][0].label
    union = [s for s in est26.steps if s.label.startswith("Union fees")][0]
    assert union.keys == ("gewerkschaftsbeitraege_neben_pauschbetrag_rule",) and union.basis
    keys = {k for s in estimate(_rich_joint()).steps for k in s.keys}
    assert {"verlustvortrag_sockel_joint", "progressionsvorbehalt_rule",
            "sparer_pauschbetrag_joint_split_rule"} <= keys
