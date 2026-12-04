"""Mein ELSTER package: a fill-in guide you follow while typing your return into Mein ELSTER yourself.

Writes `<out>/elster/`:

- `README.md`: steps, one table per Anlage (Zeile, Kennzahl, field as printed, value, person, model path),
  the values without a verified line, what you type yourself, what to check before sending.
- `lines.csv`, `lines.json`: the same mapped lines, one row each, for your own checks (`value` is the number;
  for a choice such as the Veranlagungsart it is empty/null and the text is in `value_de`).
- `estimate.md`: the estimate (with the joint vs. separate comparison for a joint return).

Zeilen and Kennzahlen come only from `steuerkit.forms`. Nothing here talks to ELSTER: no ERiC, no XML, no upload.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

from steuerkit import forms
from steuerkit.estimate import Estimate, compare_filing, estimate, render_markdown
from steuerkit.forms import FormLine, NoFormData
from steuerkit.model import TaxReturn

from .base import (
    DESCRIPTIONS,
    ESTIMATE_NOTE,
    NOT_ADVICE,
    LineValue,
    OpenItem,
    alternative_lines,
    form_name,
    format_amount_de,
    format_de,
    line_ref,
    open_items,
    placed,
)

# Order of the forms in the package (form codes of steuerkit.forms); forms filed once per person come per person.
FORM_ORDER = ("ESt1A", "N", "N-DHF", "Vorsorgeaufwand", "SA", "HH", "AGB", "KIND", "KAP", "EUER", "V")
_PER_PERSON = {"N", "N-DHF", "KAP", "EUER", "V"}
CSV_FIELDS = ("year", "form", "form_code", "line", "kz", "person", "instance", "variant", "label_de", "value",
              "value_de", "concept", "source", "note")

DISCLAIMER = [
    "> **Please read first.**",
    ">",
    "> - **Not affiliated.** steuerkit and this package are not affiliated with or endorsed by the tax "
    "administration or the operators of ELSTER. ELSTER® is a registered mark of the Freistaat Bayern.",
    "> - **Not ELSTER software.** steuerkit does not include or use ERiC, creates no ELSTER XML, transmits "
    "nothing and is not certified ELSTER software. You enter the values yourself.",
    f"> - **{NOT_ADVICE}**",
]


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _who(ret: TaxReturn, lv: LineValue) -> str:
    names = {p.id: p.name for p in ret.persons}
    who = names.get(lv.person or "", "")
    return " / ".join(x for x in (who, lv.instance) if x) or "—"


def _group_key(line: FormLine, lv: LineValue) -> tuple:
    per_person = line.form_code in _PER_PERSON
    order = FORM_ORDER.index(line.form_code) if line.form_code in FORM_ORDER else len(FORM_ORDER)
    return (order, line.form_code, lv.person if per_person else "", lv.instance)


def _group_title(ret: TaxReturn, line: FormLine, lv: LineValue) -> str:
    bits = []
    if line.form_code in _PER_PERSON and lv.person:
        bits.append({p.id: p.name for p in ret.persons}[lv.person])
    if lv.instance:
        bits.append(lv.instance)
    return line.form + (f" ({', '.join(bits)})" if bits else "")


def _note(lv: LineValue, year: int) -> str:
    text = lv.note
    alts = alternative_lines(lv, year)
    if alts:
        alt = "; ".join(f"{line_ref(r)} ({r.label_de})" for r in alts)
        text = (text + " " if text else "") + f"Other line: {alt}."
    return text


def rows(ret: TaxReturn) -> list[dict]:
    """The mapped lines as rows (the content of lines.csv / lines.json), in package order."""
    mapped, _ = placed(ret)
    mapped.sort(key=lambda m: (_group_key(*m), m[0].line, m[0].kz or ""))
    out = []
    for line, lv in mapped:
        out.append({
            "year": ret.year, "form": line.form, "form_code": line.form_code, "line": line.line, "kz": line.kz,
            "person": lv.person or "", "instance": lv.instance, "variant": lv.variant or "",
            "label_de": line.label_de, "value": None if isinstance(lv.value, str) else lv.value,
            "value_de": format_de(lv.value, lv.unit),
            "concept": lv.concept, "source": lv.source, "note": _note(lv, ret.year),
        })
    return out


def _unmapped_rows(ret: TaxReturn, unmapped: list[LineValue], extra: list[OpenItem]) -> list[str]:
    year = ret.year
    out = []
    for lv in unmapped:
        form = form_name(lv.concept)
        alts = alternative_lines(lv, year)
        if alts:
            hint = ("No single line: enter it in Mein ELSTER on the one that fits of "
                    + "; ".join(f"{line_ref(r)} ({r.label_de})" for r in alts) + ".")
        else:
            hint = f"Enter in Mein ELSTER under {form}; the line could not be verified for {year}."
        if lv.note:
            hint += f" {lv.note}"
        out.append(f"| {_cell(form)} | {_cell(DESCRIPTIONS[lv.concept])} | {format_de(lv.value, lv.unit)} | "
                   f"{_cell(_who(ret, lv))} | `{lv.source}` | {_cell(hint)} |")
    names = {p.id: p.name for p in ret.persons}
    for item in extra:
        if item.form == "—":
            hint = item.note
        else:
            hint = f"Enter in Mein ELSTER under {item.form}; the line could not be verified for {year}."
            if item.form in ("Anlage S", "Anlage G"):
                hint += (f" {item.form} exists only electronically (no printed form to verify a line against); "
                         "the profit comes from the Anlage EÜR above.")
            if item.note:
                hint += f" {item.note[0].upper()}{item.note[1:]}."
        who = " / ".join(x for x in (names.get(item.person or "", ""), item.instance) if x) or "—"
        out.append(f"| {_cell(item.form)} | {_cell(item.label)} | {format_de(item.value, item.unit)} | "
                   f"{_cell(who)} | `{item.source}` | {_cell(hint)} |")
    return out


# Order of the Anlagen in the list of step 4, by the form name as printed (forms without lines included).
_ANLAGE_ORDER = ("Anlage N", "Anlage N-Doppelte Haushaltsführung (Anlage N until 2022)",
                 "Anlage N-Doppelte Haushaltsführung", "Anlage N-AUS / Anlage AUS", "Anlage Vorsorgeaufwand",
                 "Anlage AV", "Anlage Sonderausgaben", "Anlage Haushaltsnahe Aufwendungen",
                 "Anlage Außergewöhnliche Belastungen", "Anlage Kind", "Anlage KAP", "Anlage S", "Anlage G",
                 "Anlage EÜR", "Anlage V")


def _anlagen(ret: TaxReturn, groups: dict, unmapped: list[LineValue], extra: list[OpenItem]) -> list[str]:
    """The Anlagen to choose, one entry per copy (person, child, business, property), in form order."""
    names = {p.id: p.name for p in ret.persons}
    found: dict[str, tuple[int, str]] = {}

    def add(form: str, person: str | None, instance: str) -> None:
        if form in ("ESt 1 A", "—") or form.startswith("Hauptvordruck"):
            return
        bits = [x for x in (names.get(person or "", ""), instance) if x]
        title = form + (f" ({', '.join(bits)})" if bits else "")
        order = _ANLAGE_ORDER.index(form) if form in _ANLAGE_ORDER else len(_ANLAGE_ORDER)
        found.setdefault(title, (order, title))

    for items in groups.values():
        line, lv = items[0]
        add(line.form, lv.person if line.form_code in _PER_PERSON else None, lv.instance)
    for lv in unmapped:
        add(form_name(lv.concept), lv.person, lv.instance)
    for item in extra:
        add(item.form, item.person, item.instance)
    return ["Hauptvordruck ESt 1 A (always)"] + [t for _, t in sorted(found.values())]


def _forms_note(year: int) -> str:
    try:
        n = len({r.form_code for r in forms.lines(year)})
    except NoFormData:
        return (f"steuerkit has no verified form data for {year}, so no value below has a Zeile or Kennzahl; "
                "find each field in Mein ELSTER by its name.")
    return (f"Zeilen and Kennzahlen are those of the official {year} Vordrucke ({n} form(s) with verified lines in "
            "steuerkit); Mein ELSTER uses the same Anlagen, Zeilen and Kennzahlen. Each value says which field "
            "of steuerkit's return it comes from (Herkunft).")


def readme(ret: TaxReturn, est: Estimate) -> str:
    year = ret.year
    mapped, unmapped = placed(ret)
    extra = open_items(ret)
    groups: dict[tuple, list[tuple[FormLine, LineValue]]] = defaultdict(list)
    for line, lv in mapped:
        groups[_group_key(line, lv)].append((line, lv))
    filing = "Zusammenveranlagung (joint)" if ret.filing == "joint" else "single"
    persons = ", ".join(p.name for p in ret.persons)

    out = [f"# Mein ELSTER — Ausfüllhilfe Einkommensteuererklärung {year}", ""]
    out += DISCLAIMER
    out += ["", f"Tax year {year}, filing: {filing}, persons: {persons}. {_forms_note(year)}", "",
            "## Steps", "",
            "1. **Log in to Mein ELSTER.** You need your own ELSTER account (registration with your "
            "Identifikationsnummer). Nobody else logs in for you.",
            f"2. **Start the Einkommensteuererklärung {year}.**",
            "3. **Optional: Belegabruf / vorausgefüllte Steuererklärung.** The tax administration offers a free "
            "retrieval of the certificates (Bescheinigungen) it already holds about you; you have to consent "
            "first, and the data is available at the earliest one day after your consent. If you use it, compare the prefilled values with the values below; where "
            "they differ, check your documents before you change anything.",
            "4. **Choose these Anlagen:**", ""]
    out += [f"   - {a}" for a in _anlagen(ret, groups, unmapped, extra)]
    out += ["", "5. **Enter the values below, Anlage by Anlage.** Amounts are shown with a thousands dot for "
            "reading; type them the way the field accepts them (e.g. 52000,00 for 52.000,00). After each "
            "Anlage, read the values back on screen.", ""]

    for key in sorted(groups):
        items = sorted(groups[key], key=lambda m: (m[0].line, m[0].kz or ""))
        out += [f"### {_group_title(ret, *items[0])}", "",
                "| Zeile | Kennzahl | Feld (wie im Formular) | Wert | Person | Herkunft |",
                "|---:|---:|---|---:|---|---|"]
        notes = []
        for line, lv in items:
            out.append(f"| {line.line} | {line.kz or '—'} | {_cell(line.label_de)} | "
                       f"{format_de(lv.value, lv.unit)} | {_cell(_who(ret, lv))} | `{lv.source}` |")
            n = _note(lv, year)
            if n:
                notes.append(f"- Zeile {line.line}" + (f" (Kz {line.kz})" if line.kz else "") + f": {n}")
        out += [""] + (notes + [""] if notes else [])

    out += ["## Not mapped to a verified line", ""]
    if unmapped or extra:
        out += ["These values belong in your return, but steuerkit has no verified Zeile for them in "
                f"{year}. Find the field in Mein ELSTER by its name.", "",
                "| Anlage | Feld | Wert | Person | Herkunft | Hinweis |", "|---|---|---:|---|---|---|"]
        out += _unmapped_rows(ret, unmapped, extra)
    else:
        out.append("Nothing: every value has a verified line.")

    out += ["", "## You type these yourself", "",
            "This package never contains them. Type them in Mein ELSTER from your own documents:", "",
            "- Identifikationsnummer (Steuer-ID) and, if you have one, Steuernummer",
            "- name, birth date, address, religion, marital status",
            "- IBAN and account holder for the refund",
            "- for each child: name, birth date, Identifikationsnummer, Kindschaftsverhältnis",
            "- employer details and anything else the forms ask that is not listed above", ""]

    out += ["## Check before sending", "",
            "- Let Mein ELSTER compute its own preview (the calculation it offers before sending) and compare it "
            "with the estimate in `estimate.md`:", "",
            "  | Estimate | |", "  |---|---:|",
            f"  | Festzusetzende Einkommensteuer | {format_amount_de(est.income_tax)} € |",
            f"  | Solidaritätszuschlag | {format_amount_de(est.soli)} € |",
            f"  | Kirchensteuer | {format_amount_de(est.church_tax)} € |",
            f"  | Balance (+ refund / − payment) | {format_amount_de(est.balance)} € |", "",
            "  A difference is a reason to look again, not proof of an error: the estimate simplifies, and "
            "Mein ELSTER's preview is not the assessment either.",
            "- Read every Anlage once more against the tables above and your documents.",
            "- Check that nothing is entered twice (e.g. a value retrieved by the Belegabruf and typed again).", "",
            "## Submit", "",
            "Only you submit the return, in Mein ELSTER, after checking it. steuerkit sends nothing.", "",
            "---", "", ESTIMATE_NOTE, ""]
    return "\n".join(out)


class ElsterAdapter:
    name = "elster"
    title = "Mein ELSTER (fill-in guide)"

    def render(self, ret: TaxReturn, out_dir: Path, *, est: Estimate | None = None,
               comparison: dict | None = None) -> list[Path]:
        folder = Path(out_dir) / self.name
        folder.mkdir(parents=True, exist_ok=True)
        est = est if est is not None else estimate(ret)
        if comparison is None and ret.filing == "joint":
            comparison = compare_filing(ret)
        data = rows(ret)
        files = []
        path = folder / "README.md"
        path.write_text(readme(ret, est), encoding="utf-8")
        files.append(path)
        path = folder / "lines.csv"
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
            w.writeheader()
            for r in data:
                w.writerow({k: "" if r[k] is None else r[k] for k in CSV_FIELDS})
        files.append(path)
        path = folder / "lines.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        files.append(path)
        path = folder / "estimate.md"
        path.write_text(render_markdown(est, comparison), encoding="utf-8")
        files.append(path)
        return files
