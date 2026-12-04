# Official form lines: sources and method

`<year>.json` maps each canonical steuerkit concept to the line (Zeile) of the official
income-tax Vordruck where it is entered, with the printed Kennzahl (Kz). `forms.json` lists the
forms these lines come from. All data was retrieved on **2026-12-04**.

## Sources

- **Einkommensteuer-Vordrucke** (Hauptvordruck ESt 1 A, Anlagen N, N-Doppelte Haushaltsführung,
  Vorsorgeaufwand, Sonderausgaben, Haushaltsnahe Aufwendungen, Außergewöhnliche Belastungen, Kind,
  KAP, V): the Formular-Management-System der Bundesfinanzverwaltung,
  <https://www.formulare-bfinv.de> (catalogue *Steuerformulare › Einkommensteuer*). The FMS
  generates each PDF on request, so the PDF bytes differ between downloads; the form version is the
  footer code printed on the form (e.g. `2024AnlN031NET - September 2024`), recorded in
  `forms.json` together with the sha256 of the copy that was checked.
- **Anlage EÜR**: the Vordruckmuster published by the Bundesministerium der Finanzen with its
  annual BMF letter (Bekanntmachung). `source_url` is the official BMF URL. The 2022, 2023 and 2024
  letters are no longer served there (superseded), so their bytes were taken from the
  web.archive.org copy of exactly that official URL (`archived_copy` in `forms.json`). The PDF is
  the whole letter, so `page` counts pages of the letter and `sha256` is the letter's.
- **Anlage S and Anlage G** have no official PDF. The FMS lists them but states that the Vordrucke
  for Gewinneinkünfte are no longer provided because these returns must be filed electronically
  (§ 25 Abs. 4 EStG); no BMF letter with a Vordruckmuster exists. They appear in `forms.json` with
  `pdf: null` and the reason, and no lines are recorded for them.

Mein ELSTER uses the same Anlagen, Zeilen and Kennzahlen as the printed Vordrucke, so a line here
can be found in ELSTER (or in any other frontend that shows Zeilen/Kennzahlen) under the same
form and number.

## 2026

On 2026-12-04 the 2026 Einkommensteuer-Vordrucke were not yet published (the FMS returned an
error for every `*_26` form id). Only Anlage EÜR 2026 is available (BMF letter of 1 September
2026, version `2026AnlEÜR801 - August 2026`), so `2026.json` holds the EÜR lines only.
`steuerkit.forms.lookup()` returns `[]` for any other 2026 concept.

## Entry fields

| Field | Meaning |
|---|---|
| `concept` | canonical concept (`steuerkit.forms.CANONICAL_CONCEPTS`) |
| `form`, `form_code` | form name and short code (`ESt1A`, `N`, `N-DHF`, `Vorsorgeaufwand`, `SA`, `HH`, `AGB`, `KIND`, `KAP`, `V`, `EUER`) |
| `line` | printed Zeile |
| `kz` | printed Kennzahl, or `null` where the line has none (e.g. Veranlagungsart, Summe der Werbungskosten in Anlage V) |
| `person` | `A` / `B` for the person columns or Kz pairs of a joint return, `per_anlage` for forms filed once per employee, property or business (N, N-DHF, V, EÜR), `per_child` (Anlage Kind), `null` for one field for the whole return |
| `variant` | distinguishes several lines of one concept, e.g. `tax_class_6`, Homeoffice `other_workplace_available` / `no_other_workplace` (from 2023), KAP `laut_steuerbescheinigung` |
| `label_de` | the label as printed |
| `source_url`, `page` | the official PDF and its page (1-based) |
| `retrieved` | date the official PDF was downloaded and the line read off it (ISO 8601) |
| `checked` | `full` or `confirmed`, see below |

A Kennzahl is unique only per form and line (e.g. Anlage N Kz 110 is the gross wage on one line
and the commuting days on another).

Notes on particular forms:

- **Anlage KAP** prints Kz pairs such as `210/410`: the first is entered on person A's Anlage
  KAP, the second on person B's. They are split into two entries (`person` A and B). Lines 7–15
  have two columns, "Beträge laut Steuerbescheinigung(en)" and "korrigierte Beträge"; the mapped Kz
  is the one in the "laut Steuerbescheinigung" column (`variant: laut_steuerbescheinigung`).
- **Anlage N** is filed once per employee. Wage rows carry two Kz: Steuerklasse 1–5 (no variant)
  and Steuerklasse 6 (`variant: tax_class_6`).
- **Homeoffice**: 2022 has one line (Kz 335, days worked only at home); from 2023 there are two
  (Kz 335 when another workplace is available, Kz 336 when none is).

## Labels

Labels are the printed text, taken from the layout text of the cited page, with only extraction
artefacts removed (soft hyphens and line-break hyphenation joined, glued words separated). Where a
row's own text is not meaningful alone, the section heading or column heading is put in front,
separated by `: ` (e.g. `Aufwendungen für Arbeitsmittel – soweit nicht steuerfrei ersetzt –: Summe`).
Alternatives printed side by side on one line are separated by `; `. Wording is kept as printed
in each year ("lt." in older forms, "laut" in newer ones). Line references inside the printed
text ("Zeile 85") are those of that year's form.

## How the lines were checked

Entries were selected from a line-by-line mapping of the official PDFs; seven lines that mapping
did not cover reliably were read off the PDF page during curation (Anlage V 2022 rent lines,
Anlage V "Summe der Werbungskosten" 2022–2025, Anlage Kind 2022 Schulgeld). Every entry was then
re-verified against the PDF page it cites:

1. the Kennzahl occurs as a standalone number within six text lines of the printed line number
   on that page (other line numbers and references such as "Zeilen 15 und 18" or "Nr. 22 a / b"
   do not count); for a line without a Kennzahl, the last part of the label occurs within those
   six text lines instead;
2. every word of the label occurs on that page, and each `: `/`; `-separated part of the label
   occurs there in order (allowing column text and Kennzahlen in between).

`checked: full` means the line was also read in the printed form during research; `confirmed`
means the line was spot-checked in research or read off the page during curation, and both
automated checks passed. Lines that were only parsed automatically are not included.

Lines added after an independent tax audit (Anlage N "davon mit eigenem oder zur Nutzung überlassenem
Pkw zurückgelegt" and "davon mit öffentlichen Verkehrsmitteln … zurückgelegt", Anlage
Vorsorgeaufwand "In Zeile 11 enthaltene Beiträge, aus denen sich kein Anspruch auf Krankengeld
ergibt" and "Steuerfreie Arbeitgeberzuschüsse: Private Krankenversicherung laut Nr. 24 b", Anlage KAP
Zeilen 5 and 6) were read off the PDF page and passed both checks; they are recorded as `confirmed`
in every year. The 2022 Anlage N prints the "davon mit öffentl. Verkehrsmitteln …" kilometres as a
column of Zeile 35 without a Kennzahl, whose heading is too far from the line number for check 1;
it is not mapped for 2022.

Concepts without a line:

- `av.riester`: Anlage AV has no line for the contribution amount; the provider transmits the
  contributions electronically, the form only asks for eligibility, income base and waivers.
- `n.double_household`: the doppelte Haushaltsführung (Anlage N in 2022, Anlage
  N-Doppelte Haushaltsführung from 2023) has no total line; the costs are entered on several
  lines (Fahrtkosten, Unterkunft, Verpflegung, sonstige Aufwendungen).
- Anlage N-AUS has no Kennzahl for its headline amount and is not mapped.
- Anlage S and G: no official PDF (see above).
- Every concept except the EÜR ones in 2026 (forms not published).

## Adding a year

1. Download each form of the new year from the FMS (`<form id>_<yy>`, e.g. `034027_27` for
   Anlage N) and the BMF letter with the Anlage EÜR; record URL, footer version and sha256.
2. Map the lines of the canonical concepts, reading Zeile, Kennzahl and label off the printed
   page. Line numbers and Kennzahlen move between years; never copy them from the previous year.
3. Run the same two checks on every entry (Kennzahl near the printed line number; label words
   and label parts in order on the cited page) and write `<year>.json` sorted by form order, then
   line. Add the forms to `forms.json`.
4. Run `pytest tests/test_forms.py`; extend its cross-checks with a few lines of the new year.
