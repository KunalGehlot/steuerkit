"""The official form-line registry (steuerkit/forms/data)."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from importlib import resources

import pytest

from steuerkit import forms
from steuerkit.forms import CANONICAL_CONCEPTS, FormLine, NoFormData

YEARS = forms.years()
ALL = [line for y in YEARS for line in forms.lines(y)]
FIELDS = {f.name for f in dataclasses.fields(FormLine)}

# A word every printed label of the concept contains (any one of the alternatives), so a
# line mapped to the wrong row shows up. Labels are never edited to fit this table.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "est1a.wage_replacement": ("Einkommensersatzleistungen",),
    "est1a.filing": ("Zusammenveranlagung",),
    "n.tax_class": ("Steuerklasse",),
    "n.gross_wage": ("Bruttoarbeitslohn",),
    "n.wage_tax": ("Lohnsteuer",),
    "n.soli": ("Solidaritätszuschlag",),
    "n.church_tax": ("Kirchensteuer",),
    "n.wage_replacement_certificate": ("Kurzarbeitergeld",),
    "n.commute_days": ("Tagen",),
    "n.commute_km": ("Entfernung",),
    "n.commute_public_transport_cost": ("öffentlichen Verkehrsmitteln",),
    "n.tax_free_commute_benefits": ("Arbeitgeberleistungen",),
    "n.homeoffice_days": ("Kalendertage",),
    "n.work_equipment": ("Arbeitsmittel",),
    "n.training": ("Fortbildungskosten",),
    "n.union_fees": ("Berufsverbänden",),
    "n.travel": ("Reisekosten",),
    "n.other": ("weiteren Werbungskosten", "Weitere Werbungskosten"),
    "n.employer_reimbursed": ("steuerfrei ersetzt",),
    "va.pension_employee": ("Arbeitnehmeranteil",),
    "va.pension_employer": ("Arbeitgeberanteil",),
    "va.health_employee": ("Krankenversicherung",),
    "va.care_employee": ("Pflegeversicherung",),
    "va.unemployment_employee": ("Arbeitslosenversicherung",),
    "va.private_health": ("Krankenversicherung", "Pflege-Pflichtversicherung"),
    "va.other_insurance": ("Haftpflichtversicherung",),
    "va.ruerup": ("Basisrentenverträgen",),
    "sa.church_tax_paid": ("gezahlt:",),
    "sa.church_tax_refunded": ("erstattet:",),
    "sa.donations": ("steuerbegünstigter Zwecke",),
    "sa.party_donations": ("politische Parteien",),
    "sa.first_education": ("Berufsausbildung",),
    "hh.minijob": ("Minijobs",),
    "hh.services": ("Dienstleistungen",),
    "hh.craftsmen": ("Handwerker",),
    "agb.disability_degree": ("Grad der Behinderung",),
    "agb.illness_costs": ("Krankheitskosten",),
    "agb.care_costs": ("Pflegekosten",),
    "agb.other": ("Sonstige außergewöhnliche Belastungen",),
    "agb.reimbursed": ("Versicherungsleistungen",),
    "kind.childcare": ("Kinderbetreuungskosten",),
    "kind.school_fees": ("Schulgeld",),
    "kap.income_with_withholding": ("inländischen Steuerabzug",),
    "kap.share_gains": ("Aktienveräußerungen",),
    "kap.losses_other": ("ohne Verluste aus der Veräußerung von Aktien",),
    "kap.losses_shares": ("Nicht ausgeglichene Verluste aus der Veräußerung von Aktien",),
    "kap.sparer_used": ("Sparer-Pauschbetrag",),
    "kap.withheld_kest": ("Kapitalertragsteuer",),
    "kap.withheld_soli": ("Solidaritätszuschlag",),
    "kap.withheld_church": ("Kirchensteuer",),
    "kap.foreign_income": ("Ausländische Kapitalerträge",),
    "kap.foreign_tax_paid": ("ausländische Steuern",),
    "kap.guenstigerpruefung": ("Günstigerprüfung",),
    "euer.receipts": ("Betriebseinnahmen",),
    "euer.expenses": ("Betriebsausgaben",),
    "euer.profit": ("Gewinn",),
    "v.rent_income": ("Einnahmen",),
    "v.allocations": ("Neben- / Betriebskosten", "Umlagen"),
    "v.expenses": ("Werbungskosten",),
    "v.result": ("Zurechnung",),
}


def _one(concept, year, *, base=False, **kw):
    """The single line of ``concept``; ``base=True`` keeps only the row without a variant."""
    found = forms.lookup(concept, year, **kw)
    if base:
        found = [x for x in found if x.variant is None]
    assert len(found) == 1, found
    return found[0]


def test_years_and_2026_only_euer():
    assert {2022, 2023, 2024, 2025, 2026} <= set(YEARS)
    assert {line.form_code for line in forms.lines(2026)} == {"EUER"}
    assert forms.lookup("n.gross_wage", 2026) == []
    assert forms.lookup("euer.profit", 2026)


def test_year_without_data_raises():
    with pytest.raises(NoFormData, match="2021: no official forms"):
        forms.lines(2021)
    with pytest.raises(NoFormData):
        forms.lookup("n.gross_wage", 2021)
    with pytest.raises(NoFormData):
        forms.forms(2021)


def test_raw_files_have_exactly_the_fields():
    data = resources.files("steuerkit.forms").joinpath("data")
    for y in YEARS:
        rows = json.loads(data.joinpath(f"{y}.json").read_text(encoding="utf-8"))
        assert rows
        for row in rows:
            assert set(row) == FIELDS - {"year"}, row


@pytest.mark.parametrize("line", ALL, ids=lambda x: f"{x.year}-{x.form_code}-{x.line}-{x.kz}-{x.person}")
def test_entry_is_complete(line: FormLine):
    assert line.concept in CANONICAL_CONCEPTS
    assert line.form and line.form_code
    assert isinstance(line.line, int) and line.line > 0
    assert line.kz is None or (line.kz.isdigit() and line.kz == line.kz.strip())
    assert line.person in (None, "A", "B", "per_anlage", "per_child")
    assert line.label_de.strip() and line.label_de == " ".join(line.label_de.split())
    assert "…" not in line.label_de
    assert line.source_url.startswith("https://")
    assert line.page is None or line.page > 0
    assert dt.date.fromisoformat(line.retrieved) <= dt.date.today()
    assert line.checked in ("full", "confirmed")


def test_no_duplicate_keys():
    seen = set()
    for x in ALL:
        key = (x.year, x.form_code, x.line, x.kz, x.person, x.variant)
        assert key not in seen, key
        seen.add(key)


def test_sorted_in_form_order_then_line():
    for y in YEARS:
        rows = forms.lines(y)
        order = []
        for r in rows:
            if not order or order[-1] != r.form_code:
                assert r.form_code not in order, f"{y}: {r.form_code} is not contiguous"
                order.append(r.form_code)
        for code in order:
            nums = [r.line for r in rows if r.form_code == code]
            assert nums == sorted(nums), (y, code)


def test_unmapped_concepts_are_exactly_the_documented_ones():
    # av.riester: Anlage AV has no contribution line; n.double_household: no total line
    assert CANONICAL_CONCEPTS - forms.concepts() == {"av.riester", "n.double_household"}


def test_keyword_table_covers_every_mapped_concept():
    assert forms.concepts() <= set(KEYWORDS)
    assert set(KEYWORDS) <= CANONICAL_CONCEPTS


@pytest.mark.parametrize("line", ALL, ids=lambda x: f"{x.year}-{x.concept}-{x.kz}-{x.person}-{x.variant}")
def test_label_matches_concept(line: FormLine):
    assert any(k.lower() in line.label_de.lower() for k in KEYWORDS[line.concept]), line.label_de


def test_cross_check_2024_anlage_n_gross_wage():
    x = _one("n.gross_wage", 2024, base=True)
    assert (x.form_code, x.line, x.kz) == ("N", 5, "110")
    assert x.person == "per_anlage"
    six = _one("n.gross_wage", 2024, variant="tax_class_6")
    assert (six.line, six.kz) == (5, "111")


def test_cross_check_2025_commute_km():
    x = _one("n.commute_km", 2025)
    assert (x.form_code, x.line, x.kz) == ("N", 30, "111")
    assert "Entfernung" in x.label_de


def test_cross_check_2024_est1a_wage_replacement():
    a = _one("est1a.wage_replacement", 2024, person="A")
    b = _one("est1a.wage_replacement", 2024, person="B")
    assert (a.form_code, a.line, a.kz) == ("ESt1A", 35, "120")
    assert (b.form_code, b.line, b.kz) == ("ESt1A", 35, "121")


def test_cross_check_2024_vorsorgeaufwand_pension():
    a = _one("va.pension_employee", 2024, person="A")
    b = _one("va.pension_employee", 2024, person="B")
    assert (a.form_code, a.line, a.kz) == ("Vorsorgeaufwand", 4, "300")
    assert (b.form_code, b.line, b.kz) == ("Vorsorgeaufwand", 4, "400")


def test_cross_check_2024_kap_guenstigerpruefung():
    a = _one("kap.guenstigerpruefung", 2024, person="A")
    b = _one("kap.guenstigerpruefung", 2024, person="B")
    assert (a.form_code, a.line, a.kz) == ("KAP", 4, "201")
    assert (b.form_code, b.line, b.kz) == ("KAP", 4, "401")
    assert "Günstigerprüfung" in a.label_de


def test_kap_columns_and_persons():
    for y in (2022, 2023, 2024, 2025):
        rows = forms.lookup("kap.income_with_withholding", y)
        assert {r.person for r in rows} == {"A", "B"}
        assert {r.variant for r in rows} == {"laut_steuerbescheinigung"}
        assert {r.kz for r in rows} == {"210", "410"}


def test_homeoffice_variants():
    assert [r.kz for r in forms.lookup("n.homeoffice_days", 2022)] == ["335"]
    for y in (2023, 2024, 2025):
        rows = {r.variant: r.kz for r in forms.lookup("n.homeoffice_days", y)}
        assert rows == {"other_workplace_available": "335", "no_other_workplace": "336"}


def test_anlage_n_is_per_employee():
    for y in (2022, 2023, 2024, 2025):
        for r in forms.lines(y, "N"):
            assert r.person == "per_anlage"


def test_lookup_filters_and_unknown_concept():
    assert forms.lookup("n.gross_wage", 2024, variant="nope") == []
    assert forms.lookup("no.such_concept", 2024) == []
    assert forms.lines(2024, "KAP") and all(r.form_code == "KAP" for r in forms.lines(2024, "KAP"))


def test_forms_metadata():
    for y in YEARS:
        fs = forms.forms(y)
        codes = {f["form_code"] for f in fs}
        assert {line.form_code for line in forms.lines(y)} <= codes
        for f in fs:
            assert f["title"] and f["form"]
            if f["pdf"] is None:
                assert f["form_code"] in ("S", "G")
                assert "§ 25 Abs. 4 EStG" in f["reason"]
                assert not forms.lines(y, f["form_code"])
            else:
                assert f["source_url"].startswith("https://")
                assert len(f["sha256"]) == 64
                assert f["version"]
    # the official form URL of every line is the one recorded for its form
    for y in YEARS:
        urls = {f["form_code"]: f["source_url"] for f in forms.forms(y)}
        for line in forms.lines(y):
            assert line.source_url == urls[line.form_code]


def test_years_returns_a_copy():
    ys = forms.years()
    ys.append(1999)
    assert 1999 not in forms.years()
