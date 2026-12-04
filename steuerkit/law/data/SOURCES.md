# Statutory data: sources and rules

This folder holds the statutory figures that steuerkit computes with:

- `params.json`: one entry per (key, year), covering:
  - tariff-related figures: Grundfreibetrag, Soli, Kirchensteuer;
  - family figures: Kinderfreibetrag, Kindergeld, Entlastungsbetrag, Unterhalt;
  - Werbungskosten and Pauschbeträge;
  - capital income;
  - Kleinunternehmer and Verlustabzug;
  - Sonderausgaben and Vorsorge;
  - außergewöhnliche Belastungen;
  - § 35a / § 35c;
  - child age limits;
- `tariff.json`: the § 32a EStG tariff for each Veranlagungszeitraum.

`steuerkit.law` loads both files. A key/year that is not in the data is not guessed: the
loader raises `NotVerified`.

## Where the values come from

All entries were retrieved on 2026-12-04. Each entry is a sourced value: it has its own
source URL and a verbatim quote from that page.

**Primary sources**
- Bundesgesetzblatt (recht.bund.de)
- gesetze-im-internet.de
- the Bundesfinanzministerium:
  - bundesfinanzministerium.de;
  - the amtliches Einkommensteuer-Handbuch (esth.bundesfinanzministerium.de);
  - the amtliches Lohnsteuer-Handbuch (lsth.bundesfinanzministerium.de);
  - bmf-steuerrechner.de.
- BMF letters that the BMF site no longer hosts (Basiszins 2022–2024): the original BMF PDF as
  archived by web.archive.org, under the BMF URL.
- The 2026 Altersvorsorge-Höchstbetrag: a publication of the Saxon finance ministry
  (publikationen.sachsen.de), confirmed by recomputing it from the SV-Rechengrößen on
  gesetze-im-internet.de.

**Corroboration**
- Land finance administrations: finanzamt.hessen.de, steuern.sachsen.de,
  im.baden-wuerttemberg.de and gesetze-bayern.de.

**buzer.de**
- Used only for historical versions of a provision, and only together with the BGBl reference
  that the page shows for the amending act. That reference is part of the entry's `basis`.

**Exception: Kirchensteuer rates**
- The `kirchensteuer_rate_*` entries cite a church page, the EKD site kirchensteuer-wirkt.de.
  That page is not dated.
- Official year-specific confirmation exists only for:
  - Sachsen 2022–2026 (Kirchensteuerbeschlüsse, steuern.sachsen.de);
  - Baden-Württemberg 2026 (GABl. 2026 S. 242).
- Kappung and local exceptions are not covered.

Where the law was changed retroactively within a year, the data holds the final version for
that year (for example GFB 2022 = 10 347, GFB 2024 = 11 784). `tariff.json` keeps the
superseded same-year version under `superseded_same_year`, marked as documentation only.
The code never uses it.

## Adding a value

Append an object to the list in `params.json` and keep the list sorted by `(key, year)`.
All of these fields are mandatory:

| field | content |
|---|---|
| `key` | snake_case name; reuse an existing key for a new year |
| `year` | Veranlagungszeitraum (int) |
| `value` | the number, or `null` for a `kind: "rule"` entry |
| `unit` | e.g. `EUR`, `EUR/month`, `EUR/km`, `percent`, `fraction`, `boolean`, `structured`, `rule` (descriptive units such as `EUR/child/year` are allowed) |
| `basis` | provision and the act/version that sets it, with its BGBl reference |
| `source_url` | https URL of the page or PDF the quote was taken from |
| `retrieved` | ISO date of retrieval |
| `quote` | verbatim text from `source_url` that states the value or rule (keep the source's typography) |
| `notes` | context such as retroactive changes or derivations (may be empty) |
| `kind` | `value` or `rule` |

Optional fields:
- `corroborating_sources`: a list of `{url, quote}`.
- `effective_from`: an ISO date. Use it only when a value changes within a year (for example the
  Umzugskosten Pauschalen). Such a key then has one entry per value in that year, and
  `steuerkit.law.param(key, year, on=<date>)` picks the entry in force on that date.

Most values are numbers. Two other value types exist:
- `unit: "boolean"` for a yes/no rule;
- `unit: "structured"` for a JSON object such as the § 33 Abs. 3 table.

Rules for new values:
- Never enter a value from memory or from a secondary summary.
- Do not create an entry for an unverified value. Leave it out.
- `tests/test_law.py` checks every entry. A numeric value must appear in its own quote. The
  test lists the documented exceptions, each with a substitute check. They cover:
  - values derived by statutory reference;
  - amounts stated in words;
  - quotes whose page text glues a date to the amount.

## Golden values

`tests/data/bmf_golden.json` holds 110 cases (2022–2026, Grundtarif and Splitting, 11 zvE
amounts each). They come from the official BMF calculator, "Berechnung der Einkommensteuer"
on bmf-steuerrechner.de. Each case records the calculator's tariff income tax and Soli.
`income_tax` and `soli` must reproduce every case exactly.
