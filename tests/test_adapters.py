"""Filing adapters: the model -> concept mapping, the Mein ELSTER package, the generic and Taxfix sheets."""
import csv
import json
import re

import pytest

from steuerkit.adapters.base import (
    ADAPTERS,
    DESCRIPTIONS,
    Adapter,
    LineValue,
    format_amount_de,
    format_de,
    get_adapter,
    open_items,
    placed,
    ref,
    render_all,
    values_from_return,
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
           "tax_free_commute_benefits": 300}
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
        "persons": [{"id": "A", **person}, {"id": "B", **person}],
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
    assert {lv.concept.split(".")[0] for lv in unmapped} == {"n", "va", "kap"}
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
                   "no Hilfeleistung in Steuersachen", "You are responsible for your return",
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
