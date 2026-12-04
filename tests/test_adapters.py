"""Filing adapters: the model -> concept mapping, the Mein ELSTER package, the generic and Taxfix sheets."""
import csv
import json
import re

import pytest

from steuerkit.adapters.base import (
    ADAPTERS,
    DESCRIPTIONS,
    NOT_ADVICE,
    Adapter,
    IdentifierInPackage,
    LineValue,
    format_amount_de,
    format_de,
    get_adapter,
    open_items,
    placed,
    ref,
    render_all,
    values_from_return,
    write_package_file,
)
from steuerkit.adapters.elster import readme, rows
from steuerkit.demo.personas import PERSONAS, load_persona
from steuerkit.estimate import estimate
from steuerkit.forms import CANONICAL_CONCEPTS
from steuerkit.model import TaxReturn

from test_demo import identifiers_in

ALL_RETURNS = [(name, r) for name in PERSONAS for r in load_persona(name)]
IDS = [f"{n}-{r.year}" for n, r in ALL_RETURNS]


def _persona(name: str) -> TaxReturn:
    return load_persona(name)[0]


def _full_return(year: int = 2024) -> TaxReturn:
    """A synthetic joint return with every model field set (so no mapping can silently drop one)."""
    emp = {"employer": "Muster GmbH", "tax_class": 4, "gross_wage": 40000, "wage_tax": 5000, "soli": 10,
           "church_tax": 400, "pension_employer": 3700, "pension_employee": 3700, "health_employee": 3200,
           "care_employee": 700, "unemployment_employee": 500, "wage_replacement": 800,
           "tax_free_commute_benefits": 300, "private_health_employer_subsidy": 250}
    person = {
        "church_member": True, "disability_degree": 50, "care_for_pflegegrad": 3,
        "employments": [emp, {**emp, "employer": "Beispiel AG", "tax_class": 6, "gross_wage": 6000,
                              "wage_tax": 1200}],
        "work_expenses": {"commute_days": 100, "commute_km": 12.7, "commute_public_transport_cost": 900,
                          "commute_by_car": True, "homeoffice_days": 30, "work_equipment": 250, "training": 400,
                          "job_applications": 60, "phone_internet": 120, "travel": 330, "moving": 700,
                          "double_household": 2000, "union_fees": 90, "other": 40, "employer_reimbursed": 100},
        "wage_replacement": {"elterngeld": 1000, "alg1": 500, "krankengeld": 200, "mutterschaftsgeld": 100,
                             "other": 50},
        "capital": {"income_with_withholding": 1500, "share_gains": 300, "losses_other": 20, "losses_shares": 30,
                    "sparer_used": 1000, "withheld_kest": 120, "withheld_soli": 6, "withheld_church": 9,
                    "foreign_income": 200, "foreign_tax_paid": 30, "guenstigerpruefung": True},
        "businesses": [{"kind": "freelance", "description": "Design", "receipts": 5000, "expenses": 1000},
                       {"kind": "trade", "description": "Shop", "receipts": 8000, "expenses": 3000,
                        "kleinunternehmer": False}],
        "rentals": [{"label": "Wohnung", "rent_income": 9000, "allocations": 1200, "expenses": 7000}],
        "first_education_costs": 800, "private_health": 600, "other_insurance": 150, "ruerup": 1000,
        "riester": 175, "foreign_exempt_income": 4000, "loss_carryforward": 500,
    }
    return TaxReturn.model_validate({
        "year": year, "filing": "joint", "land": "BY",
        "persons": [{"id": "A", **person}, {"id": "B", **person, "health_with_sick_pay": False}],
        "children": [{"label": "Kind 1", "birth_year": 2015, "childcare_costs": 900, "school_fees": 1200,
                      "in_education": True}],
        "household": {"minijob": 500, "services": 400, "craftsmen_labour": 700},
        "special": {"church_tax_paid": 80, "church_tax_refunded": 20, "donations": 150, "party_donations": 50},
        "extraordinary": {"illness_costs": 3000, "care_costs": 200, "other": 100, "reimbursed": 400},
    })


def _leaves(data, path=""):
    if isinstance(data, dict):
        for k, v in data.items():
            yield from _leaves(v, f"{path}.{k}" if path else k)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from _leaves(v, f"{path}[{i}]")
    else:
        yield path, data


# fields that are not values to enter: identity, labels and switches that only choose a line (the tax class is
# entered once per Anlage N, from the first certificate; class 6 certificates choose their own Kennzahlen)
NOT_VALUES = re.compile(r"(^year$|employments\[[1-9]\d*\]\.tax_class$|birth_year$|\.id$|label$|employer$|description$|kind$|^land$|^filing$|lives_with$|"
                        r"allowance_share$|church_member$|health_with_sick_pay$|commute_by_car$|kleinunternehmer$|"
                        r"in_education$)")


def _uncovered(ret: TaxReturn) -> set[str]:
    sources = " ".join(v.source for v in values_from_return(ret)) + " " + \
        " ".join(i.source for i in open_items(ret))
    sources += " filing" if ret.filing == "joint" else ""
    return {p for p, v in _leaves(ret.model_dump()) if v and not NOT_VALUES.search(p)
            and not re.search(rf"(?<![\w\[\].]){re.escape(p)}(?![\w\[])", sources)}


# ------------------------------------------------------------------------------------------------ mapping

@pytest.mark.parametrize("name,ret", ALL_RETURNS, ids=IDS)
def test_every_value_is_canonical_nonzero_and_traced(name, ret):
    values = values_from_return(ret)
    assert values
    for v in values:
        assert v.concept in CANONICAL_CONCEPTS, v
        assert v.value not in (0, 0.0, "", None), v
        assert v.source and v.person in ("A", "B", None)
    assert _uncovered(ret) == set()


def test_descriptions_cover_every_canonical_concept():
    assert set(DESCRIPTIONS) == set(CANONICAL_CONCEPTS)


def test_full_return_maps_every_field():
    ret = _full_return()
    assert _uncovered(ret) == set()
    values = values_from_return(ret)
    assert {v.concept for v in values} <= CANONICAL_CONCEPTS
    # class 1-5 and class 6 certificates go on their own Kennzahlen; the tax class is the first non-6 one
    by = {(v.concept, v.person, v.variant): v for v in values}
    assert by[("n.gross_wage", "A", None)].value == 40000
    assert by[("n.gross_wage", "A", "tax_class_6")].value == 6000
    assert by[("n.tax_class", "A", None)].value == 4
    assert by[("n.commute_km", "A", None)].value == 12  # full km, rounded down
    assert by[("n.other", "A", None)].value == 40 + 60 + 120 + 700
    assert by[("est1a.wage_replacement", "B", None)].value == 1850
    assert by[("va.other_insurance", None, None)].value == 300  # one field for the whole return
    assert by[("agb.reimbursed", None, "illness")].alternatives == ("care", "other")
    care = [i for i in open_items(ret) if i.unit == "Pflegegrad"]
    assert len(care) == 2 and format_de(care[0].value, care[0].unit) == "3"
    assert by[("euer.receipts", "A", "taxable")].instance == "Betrieb 2: Shop"
    mapped, _ = placed(ret)
    kz = {(line.form_code, line.line, line.kz, lv.person) for line, lv in mapped}
    assert ("N", 5, "110", "A") in kz and ("N", 5, "111", "A") in kz
    assert ("KAP", 7, "210", "A") in kz and ("KAP", 7, "410", "B") in kz
    assert ("Vorsorgeaufwand", 4, "300", "A") in kz and ("Vorsorgeaufwand", 4, "400", "B") in kz
    assert ("AGB", 4, "105", "A") in kz and ("AGB", 7, "155", "B") in kz
    forms = {i.form for i in open_items(ret)}
    assert {"Anlage S", "Anlage G", "Anlage N-AUS / Anlage AUS", "Anlage Kind"} <= forms


def test_full_return_renders_every_target(tmp_path):
    files = render_all(_full_return(), tmp_path)
    assert {f.relative_to(tmp_path).as_posix() for f in files} == {
        "elster/README.md", "elster/lines.csv", "elster/lines.json", "elster/estimate.md",
        "generic/entry-sheet.md", "generic/estimate.md", "taxfix/entry-sheet.md", "taxfix/estimate.md"}
    text = (tmp_path / "elster" / "README.md").read_text(encoding="utf-8")
    assert "Anlage EÜR (Person A, Betrieb 2: Shop)" in text and "Anlage V (Person B, Objekt 1: Wohnung)" in text
    assert "Anlage N-Doppelte Haushaltsführung" in text  # double household: no total line, listed as not mapped


def test_homeoffice_variant_follows_the_year():
    ret = _persona("single-employee")
    (ho,) = [v for v in values_from_return(ret) if v.concept == "n.homeoffice_days"]
    assert (ho.variant, ho.alternatives) == ("other_workplace_available", ("no_other_workplace",))
    assert "Use the line that fits" in ho.note
    old = ret.model_copy(update={"year": 2022})
    (ho22,) = [v for v in values_from_return(old) if v.concept == "n.homeoffice_days"]
    assert (ho22.variant, ho22.alternatives, ho22.note) == (None, (), "")
    assert [(line.line, line.kz) for line, lv in placed(old)[0]
            if lv.concept == "n.homeoffice_days"] == [(45, "335")]


def test_german_number_format():
    assert format_amount_de(1234.56) == "1.234,56"
    assert format_amount_de(52000) == "52.000,00"
    assert format_amount_de(0.005) == "0,01"
    assert format_amount_de(-1219.7) == "-1.219,70"
    assert format_de(190, "days") == "190" and format_de(18, "km") == "18"
    assert format_de(50, "GdB") == "50" and format_de(3, "class") == "3"
    assert format_de(1, "flag") == "Ja" and format_de("Zusammenveranlagung", "choice") == "Zusammenveranlagung"


def test_registry():
    assert set(ADAPTERS) == {"elster", "generic", "taxfix"}
    for name in ADAPTERS:
        a = get_adapter(name)
        assert isinstance(a, Adapter) and a.name == name and a.title and ADAPTERS[name] is a
    with pytest.raises(ValueError):
        get_adapter("nope")


def test_base_imports_no_adapter_or_device_module():
    import sys
    import subprocess as sp

    code = ("import sys, steuerkit.adapters.base, steuerkit.adapters.taxfix.sheet; "
            "print(any(m.startswith(('steuerkit.adapters.taxfix.device', 'steuerkit.adapters.taxfix.phone', "
            "'appium')) for m in sys.modules))")
    out = sp.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "False"


# ------------------------------------------------------------------------------------------ ELSTER package

def _elster(tmp_path, ret):
    files = get_adapter("elster").render(ret, tmp_path)
    folder = tmp_path / "elster"
    assert [f.name for f in files] == ["README.md", "lines.csv", "lines.json", "estimate.md"]
    return folder, (folder / "README.md").read_text(encoding="utf-8"), \
        json.loads((folder / "lines.json").read_text(encoding="utf-8"))


def _row(data, form_code, line, kz, person=None):
    hits = [r for r in data if (r["form_code"], r["line"], r["kz"]) == (form_code, line, kz)
            and (person is None or r["person"] == person)]
    assert len(hits) == 1, (form_code, line, kz, person, hits)
    return hits[0]


def test_single_employee_2025_lines(tmp_path):
    ret = _persona("single-employee")
    assert ret.year == 2025
    folder, text, data = _elster(tmp_path, ret)
    gross = _row(data, "N", 5, "110")
    assert (gross["value"], gross["value_de"], gross["form"]) == (52000, "52.000,00", "Anlage N")
    assert gross["source"] == "persons[0].employments[0].gross_wage"
    km = _row(data, "N", 30, "111")
    assert (km["value"], km["value_de"], km["concept"]) == (18, "18", "n.commute_km")
    assert _row(data, "N", 29, "110")["value_de"] == "190"
    assert _row(data, "N", 58, "335")["value_de"] == "40"
    assert "| 5 | 110 | Bruttoarbeitslohn einschließlich Sachbezüge | 52.000,00 | Person A |" in text
    assert "| 30 | 111 |" in text and "Anlage N, Zeile 59, Kz 336" in text
    assert "### Anlage N (Person A)" in text and "### Anlage Vorsorgeaufwand" in text
    assert "Nothing: every value has a verified line." in text


def test_family_2024_lines(tmp_path):
    ret = _persona("family")
    assert ret.year == 2024
    folder, text, data = _elster(tmp_path, ret)
    kap = _row(data, "KAP", 7, "210", "A")
    assert (kap["value_de"], kap["variant"]) == ("3.200,00", "laut_steuerbescheinigung")
    assert not [r for r in data if r["form_code"] == "KAP" and r["person"] == "B"]
    assert _row(data, "HH", 9, "214")["value_de"] == "1.800,00"
    assert _row(data, "Vorsorgeaufwand", 4, "300", "A")["value_de"] == "6.324,00"
    assert _row(data, "Vorsorgeaufwand", 4, "400", "B")["value_de"] == "2.232,00"
    assert _row(data, "KIND", 66, "51")["instance"] == "Kind 2"
    assert _row(data, "ESt1A", 35, "121", "B")["value_de"] == "3.900,00"
    assert "Joint vs. separate assessment" in (folder / "estimate.md").read_text(encoding="utf-8")
    steps = text[text.index("4. **Choose"):text.index("5. **")]
    for anlage in ("Anlage N (Person A)", "Anlage N (Person B)", "Anlage Kind (Kind 1)", "Anlage Kind (Kind 2)",
                   "Anlage KAP (Person A)", "Anlage Haushaltsnahe Aufwendungen"):
        assert f"- {anlage}\n" in steps
    assert steps.index("Anlage Kind (Kind 1)") < steps.index("Anlage Kind (Kind 2)")


def test_freelance_2025_lines(tmp_path):
    ret = _persona("freelance-side-income")
    folder, text, data = _elster(tmp_path, ret)
    assert _row(data, "EUER", 12, "111")["value_de"] == "9.500,00"
    assert _row(data, "EUER", 75, "199")["value_de"] == "2.100,00"
    assert _row(data, "EUER", 97, "219")["value_de"] == "7.400,00"
    not_mapped = text[text.index("## Not mapped to a verified line"):text.index("## You type these yourself")]
    assert re.search(r"\| Anlage S \| Gewinn aus selbständiger Arbeit[^|]*\| 7\.400,00 \|", not_mapped)
    assert "the line could not be verified for 2025" in not_mapped
    assert "Anlage S (Person A, Betrieb 1: Illustrations)" in text


def test_unmapped_value_with_candidate_lines_names_them(tmp_path):
    ret = _full_return()
    _, text, _ = _elster(tmp_path, ret)
    not_mapped = text[text.index("## Not mapped to a verified line"):text.index("## You type these yourself")]
    row = next(r for r in not_mapped.splitlines() if "employer_reimbursed" in r)
    assert "No single line" in row and "Kz 420" in row and "Kz 490" in row and "Kz 590" in row
    assert "could not be verified" not in row
    (lv,) = [v for v in values_from_return(ret) if v.concept == "n.employer_reimbursed" and v.person == "A"]
    assert ref(lv, 2024).startswith("no single line; one of: Anlage N, Zeile")


def test_student_loss_is_explained_not_entered(tmp_path):
    ret = load_persona("student-second-degree")[1]
    _, text, data = _elster(tmp_path, ret)
    assert "Verlustvortrag" in text and "Verlustfeststellungsbescheid" in text
    assert not [r for r in data if "loss_carryforward" in r["source"]]


@pytest.mark.parametrize("name,ret", ALL_RETURNS, ids=IDS)
def test_csv_and_json_agree(tmp_path, name, ret):
    folder, _, data = _elster(tmp_path, ret)
    with (folder / "lines.csv").open(encoding="utf-8", newline="") as fh:
        table = list(csv.DictReader(fh))
    assert len(table) == len(data) > 0
    for c, j in zip(table, data, strict=True):
        assert c == {k: "" if v is None else str(v) for k, v in j.items()}
        assert j["year"] == ret.year and isinstance(j["line"], int)
        assert isinstance(j["value"], (int, float)) or (j["value"] is None and j["concept"] == "est1a.filing")
    assert data == rows(ret)


def test_2026_maps_only_the_euer(tmp_path):
    ret = _persona("freelance-side-income").model_copy(update={"year": 2026})
    mapped, unmapped = placed(ret)
    assert {line.form_code for line, _ in mapped} == {"EUER"}
    assert {lv.concept.split(".")[0] for lv in unmapped} == {"n", "va", "kap", "sa"}
    _, text, data = _elster(tmp_path, ret)
    assert {r["form_code"] for r in data} == {"EUER"}
    not_mapped = text[text.index("## Not mapped to a verified line"):text.index("## You type these yourself")]
    assert "| Anlage N | Gross wage (Bruttoarbeitslohn) | 46.000,00 |" in not_mapped
    assert "the line could not be verified for 2026" in not_mapped
    assert "| Anlage S |" in not_mapped and "| Anlage EÜR |" not in not_mapped


def test_a_year_without_form_data_lists_everything_as_not_mapped():
    ret = _persona("single-employee").model_copy(update={"year": 2021})
    mapped, unmapped = placed(ret)
    assert mapped == [] and len(unmapped) == len(values_from_return(ret))
    assert "no verified form data for 2021" in readme(ret, estimate(ret))


def test_readme_disclaimer_and_steps():
    text = readme(_persona("single-employee"), estimate(_persona("single-employee")))
    assert text.startswith("# Mein ELSTER — Ausfüllhilfe Einkommensteuererklärung 2025\n")
    for phrase in ("not affiliated with or endorsed by the tax administration or the operators of ELSTER",
                   "ELSTER® is a registered mark of the Freistaat Bayern",
                   "does not include or use ERiC, creates no ELSTER XML, transmits nothing and is not certified "
                   "ELSTER software", "You enter the values yourself", "Not tax advice",
                   "its authors examine no individual case", "§ 2 Abs. 2 StBerG",
                   "sobald sie eine rechtliche Prüfung des Einzelfalls erfordert", "You are responsible for your return",
                   "own ELSTER account", "Belegabruf", "## Not mapped to a verified line",
                   "## You type these yourself", "## Check before sending", "## Submit",
                   "| Zeile | Kennzahl | Feld (wie im Formular) | Wert | Person | Herkunft |"):
        assert phrase in text, phrase
    assert text.index("Please read first") < text.index("## Steps")


# ----------------------------------------------------------------------------------- all outputs, all targets

@pytest.mark.parametrize("name,ret", ALL_RETURNS, ids=IDS)
def test_outputs_hold_no_identifiers_or_signing_claims(tmp_path, name, ret):
    files = render_all(ret, tmp_path)
    assert len(files) == 8
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert identifiers_in(text) == set(), f
        assert "ERiC-" not in text and not re.search(r"\bsign(ed|iert)\b", text, re.I), f
        assert not re.search(r"(?<!not )certified ELSTER", text), f


def test_full_return_outputs_hold_no_identifiers(tmp_path):
    for f in render_all(_full_return(), tmp_path):
        assert identifiers_in(f.read_text(encoding="utf-8")) == set(), f


def test_generic_sheet(tmp_path):
    ret = _persona("family")
    (sheet, est_md) = get_adapter("generic").render(ret, tmp_path)
    text = sheet.read_text(encoding="utf-8")
    for phrase in ("WISO Steuer (Buhl Data Service GmbH)", "CHECK24 Steuer (Verbraucherportal Deutschland GmbH)",
                   "SteuerGo (forium GmbH)", "not tested against any of them", "in their own order and words",
                   "compute differently", "None of them documents a file import", "2026-12-04",
                   "names or trademarks of their respective owners", "not affiliated with, endorsed or sponsored",
                   "## Job", "## Versicherungen", "## Kinder", "## Kapitalerträge",
                   "## Haushaltsnahe Dienstleistungen", "## Spenden",
                   "| Gross wage (Bruttoarbeitslohn) | 68.000,00 | Person A | Anlage N, Zeile 5, Kz 110 |",
                   "| Craftsmen's labour costs (Handwerkerleistungen) | 1.800,00 | — | "
                   "Anlage Haushaltsnahe Aufwendungen, Zeile 9, Kz 214 |"):
        assert phrase in text, phrase
    assert "## Vermietung" not in text  # empty topics are left out
    assert "Joint vs. separate assessment" in est_md.read_text(encoding="utf-8")
    single = get_adapter("generic").render(_persona("single-employee"), tmp_path / "s")[0].read_text("utf-8")
    assert "## Pendeln" in single and "## Homeoffice" in single
    assert "| One-way distance to the first place of work (full km) | 18 | Person A | Anlage N, Zeile 30, Kz 111 |" \
        in single
    free = get_adapter("generic").render(_persona("freelance-side-income"), tmp_path / "f")[0].read_text("utf-8")
    assert "## Selbständige Arbeit" in free and "Anlage S: no verified line for 2025" in free


def test_taxfix_sheet(tmp_path):
    ret = _persona("single-employee")
    (sheet, _) = get_adapter("taxfix").render(ret, tmp_path)
    text = sheet.read_text(encoding="utf-8")
    for phrase in ("Taxfix SE", "not affiliated with, endorsed or sponsored",
                   "Taxfix changes its screens; check each one", "scripts/phone.py", "at most 30 characters",
                   "rounded **down**", "read it back", "## 1. About you", "## 2. Job",
                   "| Z3 gross wage | 52000,00 |", "| Z4 wage tax | 8100,00 |",
                   "Certificate 1 (Muster GmbH)", "Anlage N, Zeile 30, Kz 111", "## Personal details"):
        assert phrase in text, phrase
    assert text.index("## 1. About you") < text.index("## 2. Job") < text.index("## 3. Income") \
        < text.index("## 4. Expenses") < text.index("## Personal details")
    student = get_adapter("taxfix").render(load_persona("student-second-degree")[0], tmp_path / "st")[0]
    st = student.read_text(encoding="utf-8")
    assert "## 4. Education" in st and "7800,00 (type 7800)" in st
    free = get_adapter("taxfix").render(_persona("freelance-side-income"), tmp_path / "fr")[0].read_text("utf-8")
    assert "Self-employed" in free and "| 9500,00 |" in free and "Anlage S" in free


@pytest.mark.parametrize("name,ret", ALL_RETURNS, ids=IDS)
def test_taxfix_sheet_lists_each_certificate_amount_once(tmp_path, name, ret):
    from collections import Counter

    from steuerkit.numbers import format_de as typed

    text = get_adapter("taxfix").render(ret, tmp_path)[0].read_text(encoding="utf-8")
    amounts = Counter(typed(getattr(e, f)) for p in ret.persons for e in p.employments
                      for f, v in e.model_dump().items() if isinstance(v, float) and v)
    for value, n in amounts.items():
        assert text.count(f" {value} |") == n, value
    assert not re.search(r"\| \d{1,3}(\.\d{3})+,\d\d \|", text.split("## Stop")[0])  # typed: no thousands dot


def test_line_value_defaults():
    lv = LineValue("n.gross_wage", "A", 1, "EUR", "persons[0].employments[0].gross_wage")
    assert (lv.variant, lv.note, lv.instance, lv.alternatives) == (None, "", "", ())


# ------------------------------------------------------------------------------------ audit findings (tax)

def _ret(year: int = 2024, filing: str = "single", **person) -> TaxReturn:
    persons = [{"id": "A", **person}] + ([{"id": "B"}] if filing == "joint" else [])
    return TaxReturn.model_validate({"year": year, "filing": filing, "persons": persons})


def _placed_lines(ret: TaxReturn) -> dict[str, list[tuple]]:
    out: dict[str, list[tuple]] = {}
    for line, lv in placed(ret)[0]:
        out.setdefault(lv.concept, []).append((line.form_code, line.line, line.kz, lv.person, lv.value))
    return out


def test_church_tax_withheld_by_the_employer_goes_on_sonderausgaben_zeile_4():
    ret = _persona("family")  # 2024, joint: 630 + 423 withheld by the employers, 35 withheld by the bank
    (lv,) = [v for v in values_from_return(ret) if v.concept == "sa.church_tax_paid"]
    assert lv.value == 630 + 423
    assert lv.source == "persons[0].employments[0].church_tax + persons[1].employments[0].church_tax"
    assert "withheld by the employer" in lv.note and "capital income does not go here" in lv.note
    assert _placed_lines(ret)["sa.church_tax_paid"] == [("SA", 4, "103", None, 1053)]
    # church tax paid beyond the withholding is added; the bank's church tax on capital income never is
    more = ret.model_copy(update={"special": ret.special.model_copy(update={"church_tax_paid": 47})})
    (lv,) = [v for v in values_from_return(more) if v.concept == "sa.church_tax_paid"]
    assert lv.value == 1100 and lv.source.endswith(" + special.church_tax_paid") and "47,00 €" in lv.note


def test_church_tax_on_the_sheets_is_not_typed_twice(tmp_path):
    ret = _persona("family")
    files = {f.relative_to(tmp_path).as_posix(): f.read_text(encoding="utf-8") for f in render_all(ret, tmp_path)}
    readme_text, generic, taxfix = files["elster/README.md"], files["generic/entry-sheet.md"], files["taxfix/entry-sheet.md"]
    assert "| 4 | 103 |" in readme_text and "| 1.053,00 |" in readme_text
    assert "Anlage Sonderausgaben, Zeile 4, Kz 103" in generic
    assert "fills the church tax from your wage-tax certificate itself, enter nothing more here" in generic
    # Taxfix: no table row repeats the payslip amounts (Z6); the hint gives the total and what to type when
    assert "| 1053,00 |" not in taxfix and "Church tax paid in the year (incl." not in taxfix
    assert ("Church tax paid in 2024 (Anlage Sonderausgaben, Zeile 4, Kz 103): 1053,00 in total, of which 1053,00 "
            "withheld by the employer, on the payslip(s) (Z6) above. If Taxfix takes the church tax from the payslips "
            "itself, enter nothing more; if it asks for all church tax paid in the year, enter 1053,00.") in taxfix


def test_taxfix_church_tax_paid_beyond_the_payslips(tmp_path):
    from steuerkit.adapters.taxfix.sheet import sheet

    ret = _ret(2025, church_member=True, employments=[{"gross_wage": 50000, "wage_tax": 8000, "church_tax": 621}])
    ret = ret.model_copy(update={"special": ret.special.model_copy(update={"church_tax_paid": 80})})
    text = sheet(ret, estimate(ret))
    assert text.count(" 621,00 |") == 1  # the payslip cell only
    assert "| Church tax paid beyond the wage-tax certificates | 80,00 | — | Anlage Sonderausgaben, Zeile 4, Kz 103 |" \
        in text
    assert "701,00 in total, of which 621,00 withheld by the employer" in text
    assert "and 80,00 paid otherwise (row above). If Taxfix takes the church tax from the payslips itself, enter " \
           "only 80,00; if it asks for all church tax paid in the year, enter 701,00." in text
    # without any withholding the row is the plain Zeile 4 amount
    alone = _ret(2025, church_member=True)
    alone = alone.model_copy(update={"special": alone.special.model_copy(update={"church_tax_paid": 80})})
    plain = sheet(alone, estimate(alone))
    assert "| Church tax paid in the year (incl. church tax withheld from wages) | 80,00 |" in plain
    assert "in total, of which" not in plain


def test_taxfix_no_krankengeld_is_a_question_not_a_second_amount(tmp_path):
    from steuerkit.adapters.taxfix.sheet import sheet

    ret = _ret(2024, health_with_sick_pay=False, employments=[{"gross_wage": 40000, "health_employee": 3100}])
    text = sheet(ret, estimate(ret))
    assert text.count(" 3100,00 |") == 1
    assert ("Person A: insured without an entitlement to Krankengeld. If the app asks whether your health insurance "
            "includes Krankengeld, answer No (official form: Anlage Vorsorgeaufwand, Zeile 12, Kz 322, all of the "
            "Z25 amount).") in text


def test_kap_review_of_the_withholding_when_the_sparer_pauschbetrag_is_unused():
    lines = _placed_lines(_persona("family"))  # joint allowance 2,000, banks used 1,600
    assert lines["kap.review_withholding"] == [("KAP", 5, "202", "A", 1)]
    (lv,) = [v for v in values_from_return(_persona("family")) if v.concept == "kap.review_withholding"]
    assert "1.600,00 € of the Sparer-Pauschbetrag of 2.000,00 € for both spouses" in lv.note
    assert "kap.church_tax_not_withheld" not in lines  # the bank withheld church tax
    # allowance used in full and nothing else to correct: no review
    full = _ret(2025, capital={"income_with_withholding": 3000, "sparer_used": 1000, "withheld_kest": 500})
    assert not {"kap.review_withholding"} & {v.concept for v in values_from_return(full)}
    # losses or foreign tax still to credit are reasons too; person B gets Kz 402
    for extra in ({"losses_other": 100}, {"losses_shares": 100}, {"foreign_tax_paid": 20}):
        ret = TaxReturn.model_validate({"year": 2025, "filing": "joint", "persons": [
            {"id": "A", "capital": {"income_with_withholding": 1500, "sparer_used": 1000}},
            {"id": "B", "capital": {"income_with_withholding": 3000, "sparer_used": 1000, "withheld_kest": 500,
                                    **extra}}]})
        assert _placed_lines(ret)["kap.review_withholding"] == [("KAP", 5, "402", "B", 1)], extra


def test_kap_church_member_without_church_tax_withheld():
    ret = _ret(2023, church_member=True, capital={"income_with_withholding": 3000, "sparer_used": 1000,
                                                  "withheld_kest": 500})
    assert _placed_lines(ret)["kap.church_tax_not_withheld"] == [("KAP", 6, "203", "A", 1)]
    for update in ({"church_member": False}, {"capital": {"income_with_withholding": 3000, "sparer_used": 1000,
                                                          "withheld_kest": 500, "withheld_church": 40}}):
        other = _ret(2023, **{"church_member": True, **update})
        assert "kap.church_tax_not_withheld" not in _placed_lines(other), update


def test_health_contributions_without_krankengeld():
    emp = [{"health_employee": 3000}, {"health_employee": 500}]
    assert "va.health_without_sick_pay" not in _placed_lines(_ret(2024, employments=emp))
    lines = _placed_lines(_ret(2024, employments=emp, health_with_sick_pay=False))
    assert lines["va.health_without_sick_pay"] == [("Vorsorgeaufwand", 12, "322", "A", 3500)]
    assert lines["va.health_employee"] == [("Vorsorgeaufwand", 11, "320", "A", 3500)]


def test_employer_subsidy_to_private_health_insurance():
    emp = [{"gross_wage": 90000, "private_health_employer_subsidy": 4800}]
    assert _placed_lines(_ret(2024, employments=emp))["va.employer_health_subsidy"] == [
        ("Vorsorgeaufwand", 35, "361", "A", 4800)]
    assert _placed_lines(_ret(2022, employments=emp))["va.employer_health_subsidy"] == [
        ("Vorsorgeaufwand", 38, "361", "A", 4800)]
    from steuerkit.adapters.taxfix.sheet import sheet

    text = sheet(_ret(2024, employments=emp), estimate(_ret(2024, employments=emp))).split("### 2.2")[0]
    assert "| Z24b employer subsidy to private health insurance | 4800,00 |" in text


@pytest.mark.parametrize("year,car,other", [(2022, (35, "112"), None), (2023, (34, "112"), (36, None)),
                                            (2024, (34, "112"), (36, None)), (2025, (31, "112"), (33, None))])
def test_commute_kilometres_by_means_of_transport(year, car, other):
    work = {"commute_days": 200, "commute_km": 23.9}
    by_car = _placed_lines(_ret(year, work_expenses={**work, "commute_by_car": True}))
    assert by_car["n.commute_km"][0][3:] == ("A", 23)
    assert by_car["n.commute_km_car"] == [("N", *car, "A", 23)]
    assert "n.commute_km_public_transport" not in by_car
    ret = _ret(year, work_expenses={**work, "commute_public_transport_cost": 900})
    lines = _placed_lines(ret)
    assert "n.commute_km_car" not in lines and lines["n.commute_public_transport_cost"][0][2] == "114"
    if other:
        assert lines["n.commute_km_public_transport"] == [("N", *other, "A", 23)]
    else:  # 2022: the column has no verified line; the value is listed as not mapped
        assert [lv.concept for lv in placed(ret)[1]] == ["n.commute_km_public_transport"]


def test_no_adapter_text_puts_capital_income_on_anlage_aus(tmp_path):
    ret = _ret(2025, capital={"foreign_income": 800, "foreign_tax_paid": 90})
    for f in render_all(ret, tmp_path):
        if f.name != "estimate.md":  # the estimate's own flags are not adapter text
            assert "Anlage AUS" not in f.read_text(encoding="utf-8"), f
    assert {line.line for line, lv in placed(ret)[0] if lv.concept.startswith("kap.foreign")} == {19, 41}


# ------------------------------------------------------------------------------------ identifiers (audit L7)

@pytest.mark.parametrize("field,value", [
    ("employer", "Muster GmbH DE89 3704 0044 0532 0130 00"),
    ("employer", "Steuer-ID 12 345 678 901"),
    ("employer", "Firma 12-345-678-901"),
    ("employer", "lohn@muster.example"),
    ("label", "A 21/815/08150"),
])
def test_identifiers_in_text_fields_are_refused_before_anything_is_written(tmp_path, field, value):
    if field == "employer":
        ret = _ret(2025, employments=[{"employer": value, "gross_wage": 40000}])
        where = "persons[0].employments[0].employer"
    else:
        ret = _ret(2025, label=value, employments=[{"gross_wage": 40000}])
        where = "persons[0].label"
    with pytest.raises(IdentifierInPackage, match=re.escape(where)):
        render_all(ret, tmp_path / "all")
    for name in ADAPTERS:
        with pytest.raises(IdentifierInPackage, match=re.escape(where)):
            get_adapter(name).render(ret, tmp_path / name)
    assert not any(tmp_path.rglob("*.*"))


def test_ordinary_names_and_the_demo_placeholder_iban_pass(tmp_path):
    ret = _ret(2025, label="Kim (DB12 Services)", employments=[
        {"employer": "Beispiel AG, Werk 2 / Halle 12.3", "gross_wage": 40000},
        {"employer": "DE00 0000 0000 0000 0000 00", "gross_wage": 100}])
    assert len(render_all(ret, tmp_path)) == 8


def test_package_files_are_scanned_before_writing(tmp_path):
    ret = _persona("single-employee")
    target = tmp_path / "x.md"
    with pytest.raises(IdentifierInPackage, match="x.md would contain an identifier"):
        write_package_file(target, "Zeile 5 | 52.000,00 | DE89 3704 0044 0532 0130 00 |", ret)
    assert not target.exists()
    assert write_package_file(target, "Zeile 5 | 52.000,00 |", ret).read_text(encoding="utf-8")


def test_not_advice_states_facts():
    assert NOT_ADVICE.startswith("Not tax advice. steuerkit is self-help software that processes your own data; "
                                 "its authors examine no individual case.")
    assert "§ 2 Abs. 2 StBerG" in NOT_ADVICE and NOT_ADVICE.endswith("You are responsible for your return.")
    assert "no Hilfeleistung" not in NOT_ADVICE


def test_kap_review_reasons_are_those_of_the_whole_return():
    # A has only certified losses, B only withholding: B (and A, once A has withholding too) gets Zeile 5
    a = {"id": "A", "capital": {"losses_other": 400}}
    b = {"id": "B", "capital": {"income_with_withholding": 3000, "sparer_used": 2000, "withheld_kest": 250}}
    ret = TaxReturn.model_validate({"year": 2025, "filing": "joint", "persons": [a, b]})
    assert _placed_lines(ret)["kap.review_withholding"] == [("KAP", 5, "402", "B", 1)]
    (lv,) = [v for v in values_from_return(ret) if v.concept == "kap.review_withholding"]
    assert "losses certified by a bank (Person A)" in lv.note
    a["capital"] = {"losses_other": 400, "income_with_withholding": 500, "withheld_kest": 125}
    ret = TaxReturn.model_validate({"year": 2025, "filing": "joint", "persons": [a, b]})
    assert sorted(_placed_lines(ret)["kap.review_withholding"]) == [("KAP", 5, "202", "A", 1),
                                                                     ("KAP", 5, "402", "B", 1)]
    # foreign tax of one spouse likewise
    a["capital"] = {"foreign_income": 200, "foreign_tax_paid": 30}
    ret = TaxReturn.model_validate({"year": 2025, "filing": "joint", "persons": [a, b]})
    assert _placed_lines(ret)["kap.review_withholding"] == [("KAP", 5, "402", "B", 1)]


def test_kap_review_when_the_estimate_refunds_capital_tax():
    # allowance used in full, no losses or foreign tax, but the bank withheld more than the flat tax due
    over = _ret(2025, capital={"income_with_withholding": 3000, "sparer_used": 1000, "withheld_kest": 600})
    assert estimate(over).capital_tax < 0
    (lv,) = [v for v in values_from_return(over) if v.concept == "kap.review_withholding"]
    assert "the estimate refunds" in lv.note
    exact = _ret(2025, capital={"income_with_withholding": 3000, "sparer_used": 1000, "withheld_kest": 500,
                                "withheld_soli": 27.5})
    assert estimate(exact).capital_tax == 0
    assert "kap.review_withholding" not in {v.concept for v in values_from_return(exact)}
    # personal rate chosen (Zeile 4): the capital tax balance is only the credit against the income tax, no reason
    personal = _ret(2025, capital={"income_with_withholding": 3000, "sparer_used": 1000, "withheld_kest": 500,
                                   "withheld_soli": 27.5, "guenstigerpruefung": True})
    assert estimate(personal).income["capital_personal"] > 0 and estimate(personal).capital_tax < 0
    concepts = {v.concept for v in values_from_return(personal)}
    assert "kap.guenstigerpruefung" in concepts and "kap.review_withholding" not in concepts
