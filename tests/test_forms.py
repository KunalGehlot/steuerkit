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
    "n.commute_km_car": ("Pkw zurückgelegt",),
    "n.commute_km_public_transport": ("Verkehrsmitteln, Motorrad, Fahrrad",),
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
    "va.health_without_sick_pay": ("kein Anspruch auf Krankengeld",),
    "va.care_employee": ("Pflegeversicherung",),
    "va.unemployment_employee": ("Arbeitslosenversicherung",),
    "va.private_health": ("Krankenversicherung", "Pflege-Pflichtversicherung"),
    "va.employer_health_subsidy": ("Arbeitgeberzuschüsse: Private Krankenversicherung",),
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
    "kap.review_withholding": ("Überprüfung des Steuereinbehalts",),
    "kap.church_tax_not_withheld": ("keine Kirchensteuer einbehalten",),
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


# Lines added after the tax audit, read off each year's PDF page: (concept, year) -> (form, Zeile, Kz of A / B)
AUDIT_LINES = {
    ("kap.review_withholding", y): ("KAP", 5, ("202", "402")) for y in (2022, 2023, 2024, 2025)
} | {
    ("kap.church_tax_not_withheld", y): ("KAP", 6, ("203", "403")) for y in (2022, 2023, 2024, 2025)
} | {
    ("va.health_without_sick_pay", y): ("Vorsorgeaufwand", 12, ("322", "422")) for y in (2022, 2023, 2024, 2025)
} | {
    ("va.employer_health_subsidy", 2022): ("Vorsorgeaufwand", 38, ("361", "461")),
    ("va.employer_health_subsidy", 2023): ("Vorsorgeaufwand", 35, ("361", "461")),
    ("va.employer_health_subsidy", 2024): ("Vorsorgeaufwand", 35, ("361", "461")),
    ("va.employer_health_subsidy", 2025): ("Vorsorgeaufwand", 35, ("361", "461")),
}


@pytest.mark.parametrize("key", sorted(AUDIT_LINES), ids=lambda k: f"{k[1]}-{k[0]}")
def test_cross_check_audit_person_lines(key):
    concept, year = key
    form_code, line, (kz_a, kz_b) = AUDIT_LINES[key]
    a = _one(concept, year, person="A")
    b = _one(concept, year, person="B")
    assert (a.form_code, a.line, a.kz, b.line, b.kz) == (form_code, line, kz_a, line, kz_b)
    assert a.checked == b.checked == "confirmed"


def test_cross_check_commute_km_by_mode():
    car = {y: _one("n.commute_km_car", y) for y in (2022, 2023, 2024, 2025)}
    assert {y: (r.line, r.kz) for y, r in car.items()} == {
        2022: (35, "112"), 2023: (34, "112"), 2024: (34, "112"), 2025: (31, "112")}
    other = {y: _one("n.commute_km_public_transport", y) for y in (2023, 2024, 2025)}
    assert {y: (r.line, r.kz) for y, r in other.items()} == {2023: (36, None), 2024: (36, None), 2025: (33, None)}
    # 2022 prints the column without a Kennzahl, too far from Zeile 35 for the anchor check: not mapped
    assert forms.lookup("n.commute_km_public_transport", 2022) == []
    for r in [*car.values(), *other.values()]:
        assert r.form_code == "N" and r.person == "per_anlage" and r.checked == "confirmed"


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
