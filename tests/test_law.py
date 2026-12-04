"""Tests for the sourced statutory data in steuerkit.law."""

from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from steuerkit import law
from steuerkit.law import NotVerified, Param
from steuerkit.law.tariff import LAENDER, church_tax, income_tax, soli, soli_flat

GOLDEN = json.loads((Path(__file__).parent / "data" / "bmf_golden.json").read_text(encoding="utf-8"))
YEARS = [2022, 2023, 2024, 2025, 2026]

# German number in a quote: "10.347", "10 347" (also NBSP / thin space), "1.088,67",
# "0,42", "5,5", "-0,05", plain "250", and fractions "3/4" or "¾". Thousands separators are
# dropped and the decimal comma becomes ".".
_SEP = "[.   ]"
_GROUPED = re.compile(r"(?<![\d,])\d{1,3}(?:" + _SEP + r"\d{3})+(?:,\d+)?(?![\d])")
_PLAIN = re.compile(r"(?<![\d])\d+(?:,\d+)?(?![\d])")
_NEGATIVE = re.compile(r"(?:(?<=\s)|^)[-−–](\d+(?:,\d+)?)(?![\d])")
_FRACTION = re.compile(r"(?<![\d])(\d+)/(\d+)(?![\d])")
_VULGAR = {"¼": Decimal("0.25"), "½": Decimal("0.5"), "¾": Decimal("0.75")}


def _to_dec(token: str) -> Decimal:
    token = re.sub(_SEP, "", token)
    return Decimal(token.replace(",", "."))


def numbers_in(text: str) -> set[Decimal]:
    """All numbers a German-formatted text states (tolerant: grouped and ungrouped reads)."""
    found = {_to_dec(m.group()) for m in _GROUPED.finditer(text)}
    found |= {_to_dec(m.group()) for m in _PLAIN.finditer(text)}
    found |= {-_to_dec(m.group(1)) for m in _NEGATIVE.finditer(text)}
    found |= {Decimal(a) / Decimal(b) for a, b in _FRACTION.findall(text) if int(b)}
    found |= {v for ch, v in _VULGAR.items() if ch in text}
    return found


def _dec(v) -> Decimal:
    return Decimal(str(v))


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# --------------------------------------------------------------------------- params.json


def test_params_entries_are_complete_and_unique():
    params = law.all_params()
    assert params, "params.json is empty"
    seen = set()
    for p in params:
        where = f"{p.key}/{p.year}"
        assert isinstance(p, Param)
        assert re.fullmatch(r"[a-z0-9_]+", p.key), where
        assert 2000 <= p.year <= 2100, where
        assert p.basis.strip(), where
        assert p.source_url.startswith("https://"), where
        assert dt.date.fromisoformat(p.retrieved).isoformat() == p.retrieved, where
        assert p.quote.strip(), where
        assert p.unit.strip(), where
        assert p.kind in {"value", "rule"}, where
        if p.kind == "rule":
            assert p.value is None and p.unit == "rule", where
        elif p.unit == "boolean":
            assert isinstance(p.value, bool), where
        elif p.unit == "structured":
            assert isinstance(p.value, dict) and p.value, where
        else:
            assert _is_number(p.value), where
        if p.effective_from:
            assert dt.date.fromisoformat(p.effective_from).isoformat() == p.effective_from, where
            assert int(p.effective_from[:4]) <= p.year, where
        for url, quote in p.corroborating_sources:
            assert url.startswith("https://") and quote.strip(), where
        ident = (p.key, p.year, p.effective_from)
        assert ident not in seen, f"duplicate {ident}"
        seen.add(ident)


def test_params_json_is_sorted_and_has_no_local_paths():
    raw = law._read_json("params.json")
    assert isinstance(raw, list)
    order = [(e["key"], e["year"], e.get("effective_from", "")) for e in raw]
    assert order == sorted(order)
    allowed = {"key", "year", "value", "unit", "basis", "source_url", "retrieved", "quote",
               "notes", "kind", "corroborating_sources", "effective_from"}
    for e in raw:
        assert set(e) <= allowed, (e["key"], set(e) - allowed)
    text = json.dumps(raw, ensure_ascii=False)
    home = "/" + "Users" + "/"  # spelled out so this file itself holds no home path
    for marker in (home, "/private/", "/tmp/", "file://", "raw/"):
        assert marker not in text


def test_buzer_sources_carry_their_bgbl_reference():
    for p in law.all_params():
        if "buzer.de" in p.source_url:
            assert "BGBl" in p.basis, f"{p.key}/{p.year}: buzer.de source without BGBl reference"


def _same_year(key: str, p: Param):
    return law.value(key, p.year, on=p.effective_from or None)


# Keys whose own quote does not state the number. Each has a reason and a substitute check
# that must hold for every entry of that key whose quote lacks the number.
QUOTE_EXCEPTIONS = {
    # § 33a Abs. 1 Satz 1 EStG: "bis zur Höhe des Grundfreibetrags" (derived by reference).
    "unterhalt_hoechstbetrag": lambda p: "Grundfreibetrag" in p.quote
    and p.value == law.value("grundfreibetrag", p.year),
    # Primary quote is § 66 Abs. 1 Satz 4; the 100 EUR is in Satz 2 (corroborating quote).
    "kinderbonus_once": lambda p: any(
        _dec(p.value) in numbers_in(q) for _, q in p.corroborating_sources
    ),
    # Statute says "zwei Drittel" in words; stored as percent 66.666667 (use 2/3 exactly).
    "kinderbetreuung_share": lambda p: "zwei Drittel" in p.quote
    and abs(_dec(p.value) - Decimal(200) / 3) < Decimal("0.00001"),
    # § 10d Abs. 2: "1 Million Euro" in words.
    "verlustvortrag_sockel_single": lambda p: "1 Million Euro" in p.quote and p.value == 1_000_000,
    # § 10d Abs. 2 Satz 2: "2 Millionen Euro" in words, twice the single Sockelbetrag.
    "verlustvortrag_sockel_joint": lambda p: "2 Millionen Euro" in p.quote and p.value == 2_000_000
    and p.value == 2 * _same_year("verlustvortrag_sockel_single", p),
    # Ländergruppe 1: "in voller Höhe" (full amount) in words.
    "unterhalt_laendergruppe_1_fraction": lambda p: "in voller Höhe" in p.quote and p.value == 1,
    # § 34g Satz 2 states the max reduction; max expenses = reduction / 50 %.
    "parteispenden_34g_max_expenses_single": lambda p: _dec(p.value)
    == _dec(_same_year("parteispenden_34g_max_reduction_single", p))
    / (_dec(_same_year("parteispenden_34g_rate", p)) / 100),
    "parteispenden_34g_max_expenses_joint": lambda p: _dec(p.value)
    == _dec(_same_year("parteispenden_34g_max_reduction_joint", p))
    / (_dec(_same_year("parteispenden_34g_rate", p)) / 100),
    # § 10c Satz 2: "verdoppelt sich der Sonderausgaben-Pauschbetrag".
    "sonderausgaben_pauschbetrag_joint": lambda p: "verdoppelt" in p.quote
    and p.value == 2 * _same_year("sonderausgaben_pauschbetrag_single", p),
    # § 10 Abs. 3 Satz 2: "verdoppelt sich der Höchstbetrag" (2026 has no EStH table yet).
    "altersvorsorge_hoechstbetrag_joint": lambda p: "verdoppelt" in p.quote
    and p.value == 2 * _same_year("altersvorsorge_hoechstbetrag_single", p),
    # § 20 Abs. 2 InvStG: "die Hälfte der für Aktienfonds geltenden Aktienteilfreistellung".
    "teilfreistellung_mischfonds_private": lambda p: "Hälfte" in p.quote
    and _dec(p.value) == _dec(_same_year("teilfreistellung_aktienfonds_private", p)) / 2,
    # § 35c Abs. 1 (2026 quote is the statute): caps 14 000 + 14 000 + 12 000.
    "35c_max": lambda p: {Decimal(14000), Decimal(12000)} <= numbers_in(p.quote)
    and p.value == 14000 + 14000 + 12000,
    # LStH page text glues date and amount ("1. April 2022886 €"); the amount ends the run.
    "umzug_sonstige_auslagen_berechtigter": lambda p: re.search(rf"\d{{4}}{p.value} €", p.quote),
    "umzug_sonstige_auslagen_weitere_person": lambda p: re.search(rf"\d{{4}}{p.value} €", p.quote),
    "umzug_sonstige_auslagen_ohne_wohnung": lambda p: re.search(rf"\d{{4}}{p.value} €", p.quote),
}


def _quote_misses_number(p: Param) -> bool:
    return p.kind == "value" and _is_number(p.value) and _dec(p.value) not in numbers_in(p.quote)


def test_numeric_values_appear_in_their_quote():
    missing = [
        (p.key, p.year, p.value, p.quote)
        for p in law.all_params()
        if _quote_misses_number(p) and p.key not in QUOTE_EXCEPTIONS
    ]
    assert not missing, missing


def test_quote_exceptions_hold_their_substitute_check_and_are_not_stale():
    failing_keys = set()
    for p in law.all_params():
        if _quote_misses_number(p):
            failing_keys.add(p.key)
            if p.key in QUOTE_EXCEPTIONS:
                assert QUOTE_EXCEPTIONS[p.key](p), (p.key, p.year, p.value, p.quote)
    assert set(QUOTE_EXCEPTIONS) == failing_keys


# Non-numeric values. Booleans state a rule (no number to find). The one structured table is
# checked against its quote; the child rows of § 33 Abs. 3 are cut off by the 300-character
# quote limit and are quoted in the entry's notes instead.
def test_boolean_and_structured_values():
    structured = [p for p in law.all_params() if isinstance(p.value, dict)]
    assert {p.key for p in structured} == {"za_belastung_table"}
    for p in structured:
        stated = numbers_in(p.quote)
        bounds = {b[k] for b in p.value["brackets_eur"] for k in ("gde_from", "gde_to")}
        assert {Decimal(b) for b in bounds if b} <= stated
        pct = p.value["percent"]
        for row in ("no_children_grundtarif", "no_children_splitting"):
            assert {Decimal(x) for x in pct[row]} <= stated
        notes = numbers_in(p.notes)
        for row in ("children_1_or_2", "children_3_plus"):
            assert {Decimal(x) for x in pct[row]} <= notes
            assert " ".join(str(x) for x in pct[row]) in p.notes
    for p in law.all_params():
        if isinstance(p.value, bool):
            assert p.unit == "boolean" and len(p.quote) > 20


def test_number_parser_is_tolerant():
    assert Decimal(10347) in numbers_in("1. bis 10.347 Euro (Grundfreibetrag):")
    assert Decimal(11784) in numbers_in("1. bis 11 784 Euro (Grundfreibetrag):")
    assert Decimal(11784) in numbers_in("bis 11 784 Euro")
    assert Decimal("1088.67") in numbers_in("(1.088,67 · y + 1.400) · y")
    assert Decimal("5.5") in numbers_in("beträgt 5,5 Prozent")
    assert Decimal("17671.20") in numbers_in("0,45 · x - 17.671,20")
    assert Decimal("-0.05") in numbers_in("einen Wert von -0,05 Prozent")
    assert Decimal("0.75") in numbers_in("mit 3/4") and Decimal("0.75") in numbers_in("mit ¾")


# Cross-checks of well-known figures, each read in the source cited by its entry.
@pytest.mark.parametrize(
    "key,expected",
    [
        ("arbeitnehmer_pauschbetrag", {2022: 1200, 2023: 1230, 2024: 1230, 2025: 1230, 2026: 1230}),
        ("entfernungspauschale_km_1_20", {2025: 0.30, 2026: 0.38}),
        ("entfernungspauschale_from_km_21", {2022: 0.38, 2026: 0.38}),
        ("homeoffice_per_day", {2022: 5, 2023: 6, 2024: 6, 2025: 6, 2026: 6}),
        ("homeoffice_max_year", {2022: 600, 2023: 1260, 2024: 1260, 2025: 1260, 2026: 1260}),
        ("sparer_pauschbetrag_single", {2022: 801, 2023: 1000, 2024: 1000, 2025: 1000, 2026: 1000}),
        ("sparer_pauschbetrag_joint", {2022: 1602, 2023: 2000, 2024: 2000, 2025: 2000, 2026: 2000}),
        ("ausbildungsfreibetrag", {2022: 924, 2023: 1200, 2024: 1200, 2025: 1200, 2026: 1200}),
        ("kinderbetreuung_cap", {2024: 4000, 2025: 4800, 2026: 4800}),
        ("grundfreibetrag", {2022: 10347, 2024: 11784, 2026: 12348}),
    ],
)
def test_report_cross_checks(key, expected):
    for year, v in expected.items():
        assert law.value(key, year) == v, (key, year)


def test_kinderbetreuung_share_2025_is_80_percent():
    p = law.param("kinderbetreuung_share", 2025)
    assert p.unit == "percent" and _dec(p.value) / 100 == Decimal("0.8")


def test_values_changing_within_a_year_need_a_date():
    key = "umzug_sonstige_auslagen_berechtigter"
    with pytest.raises(law.AmbiguousParam, match="pass on="):
        law.value(key, 2022)
    assert law.value(key, 2022, on="2022-03-31") == 870
    assert law.value(key, 2022, on=dt.date(2022, 4, 1)) == 886
    assert law.value(key, 2023) == 886
    assert law.value(key, 2024, on="2024-03-01") == 964
    assert law.has(key, 2024)
    p = law.param(key, 2024, on="2024-12-31")
    assert p.effective_from == "2024-03-01"
    assert law.cite(key, 2024, on="2024-12-31").endswith(p.source_url)


# --------------------------------------------------------------------------- API


def test_years():
    assert law.years() == YEARS


def test_param_value_has_cite():
    p = law.param("grundfreibetrag", 2026)
    assert p.value == law.value("grundfreibetrag", 2026)
    assert law.has("grundfreibetrag", 2026)
    c = law.cite("grundfreibetrag", 2026)
    assert c.startswith("§ 32a Abs. 1 EStG") and c.endswith(p.source_url) and " — https://" in c


def test_missing_key_or_year_raises_not_verified():
    with pytest.raises(NotVerified) as exc:
        law.param("grundfreibetrag", 2019)
    assert str(exc.value) == (
        "grundfreibetrag is not verified for 2019 (no sourced value in steuerkit/law/data)"
    )
    assert isinstance(exc.value, LookupError)
    with pytest.raises(NotVerified, match=r"^no_such_key is not verified for 2024 \(no sourced"):
        law.value("no_such_key", 2024)
    assert not law.has("no_such_key", 2024)
    with pytest.raises(NotVerified):
        law.cite("grundfreibetrag", 2030)
    with pytest.raises(NotVerified):
        income_tax(50000, 2021)


def test_rule_entries_have_null_value_and_quote():
    rules = [p for p in law.all_params() if p.kind == "rule"]
    assert rules
    for p in rules:
        assert p.value is None and p.quote.strip()
    assert law.value("soli_capital_income_rule", 2025) is None


# --------------------------------------------------------------------------- tariff.json


def _tariff_years():
    return {int(y): d for y, d in law._read_json("tariff.json")["years"].items()}


@pytest.mark.parametrize("year", YEARS)
def test_tariff_record_is_sourced(year):
    t = _tariff_years()[year]
    assert t["basis"].strip() and "§ 32a" in t["basis"]
    assert t["source_url"].startswith("https://")
    assert dt.date.fromisoformat(t["retrieved"])
    assert t["quote"].strip() and t["rounding"].strip() and t["splitting"].strip()
    sup = t["superseded_same_year"]
    assert sup is None or sup["status"].startswith("SUPERSEDED")


@pytest.mark.parametrize("year", YEARS)
def test_tariff_zones_are_contiguous_and_match_grundfreibetrag(year):
    zones = _tariff_years()[year]["zones"]
    assert len(zones) == 5 and zones[0]["from"] == 0 and zones[-1]["to"] is None
    for prev, cur in zip(zones, zones[1:], strict=False):
        assert cur["from"] == prev["to"] + 1
    assert zones[0]["to"] == law.value("grundfreibetrag", year)
    # The quote states the end of zone 1 or the start of zone 2 (source typography).
    gfb = Decimal(zones[0]["to"])
    assert {gfb, gfb + 1} & numbers_in(_tariff_years()[year]["quote"])


ZONE_COEFFICIENTS = {
    1: ("zone2_a", "zone2_b"),
    2: ("zone3_a", "zone3_b", "zone3_c"),
    3: ("zone4_rate", "zone4_sub"),
    4: ("zone5_rate", "zone5_sub"),
}


@pytest.mark.parametrize("year", YEARS)
def test_tariff_coefficients_appear_in_quoted_formulas(year):
    """zones[].formula is the verbatim formula text of the source; its numbers must equal
    the coefficients the code computes with (zone by zone). The year's `quote` is only an
    excerpt for some years, so the formula strings are the quoted text checked here."""
    t = _tariff_years()[year]
    coeffs = t["coefficients"]
    used = set()
    for idx, names in ZONE_COEFFICIENTS.items():
        formula = t["zones"][idx]["formula"]
        stated = numbers_in(formula)
        for name in names:
            assert _dec(coeffs[name]) in stated, (year, name, coeffs[name], formula)
            used.add(name)
    assert used == set(coeffs)
    # Where the quote holds a formula, it must agree with the zone formula text.
    for idx in ZONE_COEFFICIENTS:
        formula = t["zones"][idx]["formula"]
        if formula in t["quote"]:
            assert numbers_in(formula) <= numbers_in(t["quote"])


# --------------------------------------------------------------------------- golden BMF cases


def test_golden_file_metadata():
    assert GOLDEN["source_url"].startswith("https://www.bmf-steuerrechner.de/")
    assert GOLDEN["retrieved"] == "2026-12-04"
    assert GOLDEN["method"].strip() and GOLDEN["source"].strip()
    assert len(GOLDEN["cases"]) == 110
    combos = {(c["year"], c["tarif"]) for c in GOLDEN["cases"]}
    assert combos == {(y, t) for y in YEARS for t in ("grund", "splitting")}


@pytest.mark.parametrize(
    "case", GOLDEN["cases"], ids=lambda c: f"{c['year']}-{c['tarif']}-{c['zve']}"
)
def test_golden_income_tax_and_soli(case):
    joint = case["tarif"] == "splitting"
    tax = income_tax(case["zve"], case["year"], splitting=joint)
    assert tax == case["income_tax"]
    assert soli(tax, case["year"], joint=joint) == case["soli"]


# --------------------------------------------------------------------------- tariff details


def test_income_tax_rounding_and_edges():
    assert income_tax(0, 2026) == 0
    assert income_tax(-5000, 2026) == 0
    assert income_tax(-5000, 2026, splitting=True) == 0
    gfb = law.value("grundfreibetrag", 2026)
    assert income_tax(gfb, 2026) == 0
    assert income_tax(gfb + 0.99, 2026) == 0  # zvE rounded down to full euro
    assert income_tax(60000.99, 2024) == income_tax(60000, 2024)
    assert income_tax(80001.5, 2025, splitting=True) == 2 * income_tax(40000, 2025)
    assert isinstance(income_tax(50000, 2023), int)


def test_soli_freigrenze_and_truncation():
    fg = law.value("soli_freigrenze_single", 2025)
    assert soli(fg, 2025) == 0.0
    assert soli(fg + 1, 2025) > 0
    assert soli(law.value("soli_freigrenze_joint", 2025), 2025, joint=True) == 0.0
    # 5.5 % of 100 001 = 5 500.055 -> 5 500.05 (cent fractions dropped); far above the
    # Milderungszone, so the cap does not apply.
    assert soli(100001, 2025) == 5500.05
    assert soli(0, 2025) == 0.0


def test_soli_flat():
    assert soli_flat(1000) == 55.0
    assert soli_flat(1000.99, year=2024) == 55.05  # 55.05445 -> 55.05
    assert soli_flat(0) == 0.0
    with pytest.raises(NotVerified):
        soli_flat(100, year=2019)


# --------------------------------------------------------------------------- church tax


@pytest.mark.parametrize("year", YEARS)
def test_church_tax_rates(year):
    for code in LAENDER:
        expected = 8 if code in {"BW", "BY"} else 9
        assert law.value(f"kirchensteuer_rate_{code.lower()}", year) == expected
        assert church_tax(1000, year, code) == pytest.approx(expected * 10)
        assert church_tax(1000, year, code.lower()) == church_tax(1000, year, code)


def test_church_tax_unknown_land_and_year():
    with pytest.raises(ValueError, match="unknown Bundesland code 'XX'"):
        church_tax(1000, 2025, "XX")
    with pytest.raises(NotVerified):
        church_tax(1000, 2019, "BY")
    assert church_tax(0, 2025, "NW") == 0.0


# --------------------------------------------------------------------------- entries used by the estimator


def test_entfernungspauschale_tier_boundary():
    for year in (2022, 2023, 2024, 2025):
        p = law.param("entfernungspauschale_tier_km", year)
        assert p.kind == "value" and p.value == 20 and "der ersten 20 Kilometer" in p.quote
        assert law.value("entfernungspauschale_km_1_20", year) < law.value("entfernungspauschale_from_km_21", year)
    p = law.param("entfernungspauschale_tier_km", 2026)
    assert p.kind == "rule" and p.value is None and "ersten" not in p.quote
    assert law.value("entfernungspauschale_km_1_20", 2026) == law.value("entfernungspauschale_from_km_21", 2026)


def test_union_dues_rule_only_from_2026():
    assert [y for y in YEARS if law.has("gewerkschaftsbeitraege_neben_pauschbetrag_rule", y)] == [2026]
    p = law.param("gewerkschaftsbeitraege_neben_pauschbetrag_rule", 2026)
    assert "Gewerkschaften" in p.quote and "neben den Pauschbeträgen" in p.quote
    assert any("Veranlagungszeitraum 2026" in q for _, q in p.corroborating_sources)


def test_new_rule_entries_cover_all_years():
    for key, phrase in (("progressionsvorbehalt_rule", "besondere Steuersatz"),
                        ("sparer_pauschbetrag_joint_split_rule", "je zur Hälfte"),
                        ("verlustvortrag_sockel_joint", "2 Millionen Euro")):
        for year in YEARS:
            p = law.param(key, year)
            assert phrase in p.quote, (key, year)
    assert law.value("verlustvortrag_sockel_joint", 2025) == 2_000_000
    p32b = law.param("progressionsvorbehalt_rule", 2024)
    assert "no rounding rule" in p32b.notes
    assert any("Nummer 2 bis 5" in q for _, q in p32b.corroborating_sources)
    sp22 = law.param("sparer_pauschbetrag_joint_split_rule", 2022)
    assert "801" in sp22.notes and any("801" in q for _, q in sp22.corroborating_sources)


@pytest.mark.parametrize("year", YEARS)
def test_top_zone_from(year):
    from steuerkit.law.tariff import top_zone_from

    start = top_zone_from(year)
    # the top zone is the 45 % zone: the marginal rate there is the zone-5 coefficient
    assert income_tax(start + 1000, year) - income_tax(start, year) == pytest.approx(
        1000 * law._tariff(year)["coefficients"]["zone5_rate"], abs=1)
    with pytest.raises(NotVerified):
        top_zone_from(2021)
