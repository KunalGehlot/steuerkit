# steuerkit

steuerkit helps you prepare your **own** German income-tax return (Einkommensteuererklärung) from your own
documents and bank statements. It turns them into cited facts that you review, builds a tool-neutral return file,
computes a deterministic estimate in which every step cites its legal basis, and writes a line-by-line package for
**Mein ELSTER**, the tax administration's free portal. Adapters also write an entry sheet for commercial tax
software and one for the Taxfix app, with an optional guarded phone runner. You type the values into your
frontend, check them and submit them yourself; steuerkit transmits nothing to the tax authorities or to any
frontend.

> **Please read first.**
>
> - **Not tax advice.** steuerkit is self-help software that processes your own data on your own computer (only
>   `ingest` and `advise` send document contents to a model provider, see
>   [Models, cost, privacy](#models-cost-privacy)); its authors examine no individual case. § 2 Abs. 2 StBerG
>   defines *Hilfeleistung in Steuersachen* as "jede Tätigkeit in fremden Angelegenheiten im Anwendungsbereich
>   dieses Gesetzes, sobald sie eine rechtliche Prüfung des Einzelfalls erfordert". Who may give tax help as a
>   business is set by § 3 StBerG (among others Steuerberater, Steuerbevollmächtigte, Rechtsanwälte,
>   Wirtschaftsprüfer, vereidigte Buchprüfer) and, within their limits, § 4 StBerG (Lohnsteuerhilfevereine). For a
>   complex case, consult one of them. Don't use steuerkit to prepare other people's returns as a business.
>   **You are responsible for your return** and for every value you submit.
> - **Not affiliated.** steuerkit is not affiliated with, endorsed or sponsored by the German tax administration
>   (Bundeszentralamt für Steuern, the tax authorities of the Länder, the operators of ELSTER), Taxfix SE, Buhl Data
>   Service GmbH (WISO Steuer), Verbraucherportal Deutschland GmbH (CHECK24 Steuer) or forium GmbH (SteuerGo).
>   ELSTER® is a registered mark of the Freistaat Bayern. Mein ELSTER, Taxfix, WISO, CHECK24 and SteuerGo are names
>   or trademarks of their respective owners and are used here only to name the products steuerkit writes for.
> - **Not ELSTER software.** steuerkit does not include or use ERiC (the ELSTER interface library), creates no ELSTER
>   XML and transmits nothing to the tax authorities. ERiC is provided to software manufacturers who register in the
>   ELSTER developer area; its licence lets a manufacturer integrate it into its own product and does not permit
>   transferring the right of use to third parties or sub-licensing (ERiC licence agreement, §§ 1 and 4). So you
>   type the values into Mein ELSTER (or your tax software) yourself.
> - **Estimates are estimates.** `estimate.md` is computed from your inputs, with the simplifications it lists. The
>   Finanzamt's assessment (Bescheid) is binding. The statutory data was retrieved on 2026-12-04; laws and forms
>   change, sometimes retroactively.
> - The software is provided "as is", without warranty of any kind (see
>   [License](#license-and-commercial-use)).

## Try it offline

No model call, no API key, no `config.yaml`, no phone:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
python -m steuerkit demo                              # output in work/demo/ (or --out DIR)
python -m steuerkit demo --persona single-employee    # only this persona (repeatable)
```

The demo runs the real code on synthetic data, in four parts:

1. **advise, deterministic part:** the per-year table (residency, study status, deadlines) and the bank-statement
   signals of a fictional person, plus a **canned, clearly labelled** example analysis in `work/advice.md` inside
   the output folder. No model is called.
2. **review:** a review plan applied to a synthetic ledger (`work/2023/` inside the output folder).
3. **Taxfix phone runner:** the real runner and guardrails against an offline fixture driver with synthetic
   Taxfix-like screens. Normal taps and typing pass; submit and pay taps, IBAN fields and values, blind taps next to
   a submit button, a plain `alert accept`/`alert dismiss` on a payment alert and a stale-screen batch are refused.
4. **Personas:** synthetic returns through the real estimator and all three packages, each in
   `personas/<persona>/<year>/` (`return.yaml`, `estimate.md`, `elster/`, `generic/`, `taxfix/`):

   | Persona | Year(s) | Shows |
   |---|---|---|
   | `single-employee` | 2025 | itemised Werbungskosten above the Pauschbetrag |
   | `family` | 2024 | joint return, splitting tariff, children (Günstigerprüfung), § 35a, Progressionsvorbehalt, joint vs. separate comparison |
   | `student-second-degree` | 2023, 2024 | loss year with Verlustfeststellung, loss carried into the next year |
   | `freelance-side-income` | 2025 | side business (Anlage EÜR, Anlage S), capital income |

`--persona` selects personas only; parts 1 to 3 always run. The command checks its own outcomes and exits non-zero
if one fails. The output folder is recreated on every run; a folder that is not a previous demo output is left
alone.

## How it works

```
profile + statements of every year ─► advise ─► work/advice.md: which years to file, deadlines,
                                      (model)   savings, obligations, questions

per tax year Y:
input/Y/documents, input/Y/statements ─► ingest ─► work/Y/ledger.json ─► review ─► confirmed facts
config.yaml user_facts                   (model)   every fact cited      you: y / n / edit, or --plan
                                                   (page + quote, or a bank booking)
confirmed facts ─► intake ─► work/Y/return.yaml   (tool-neutral; you can also write it by hand)
                             asks only what the ledger, an earlier return.yaml and your profile can't answer

return.yaml ─► estimate ─► estimate.md   (every step with its legal basis; --compare: joint vs. separate)
return.yaml ─► package  ─► elster/  (Mein ELSTER: Anlage, Zeile, Kennzahl per value)   default
                           generic/ (entry sheet by topic for commercial tax software)
                           taxfix/  (entry sheet in the order of the Taxfix app's screens)

you ─► type the values into Mein ELSTER (or your frontend) ─► read every value back ─► review ─► you submit
```

- **Calls a model:** `ingest` (reads documents, classifies bank bookings, consolidates its questions) and `advise`
  (the cross-year analysis).
- **Fully offline and deterministic:** `review`, `intake`, `estimate`, `package`, `demo`, `init`. `estimate` and
  `package` need no `config.yaml`: they take a return file.
- **Talks to a device:** only `doctor` and `scripts/phone.py` (Taxfix adapter).

The full procedure, from staging documents to after the Bescheid, is in [PLAYBOOK.md](PLAYBOOK.md); templates for
its working files are in `templates/`.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .                    # Python 3.11 or newer
python -m steuerkit init            # writes config.yaml from config.example.yaml
```

`estimate`, `package` and `demo` work right away. `ingest` and `advise` call a model: either through the `claude`
CLI you are logged in to (default, `llm.backend: claude_code`), or through the Anthropic API with
`ANTHROPIC_API_KEY` (`llm.backend: api`); see [Models, cost, privacy](#models-cost-privacy). Only the Taxfix phone
runner needs a Mac, Xcode and Appium ([Taxfix adapter](#taxfix-adapter-optional)).

## Coverage

### Years

- **Statutory data and estimate: 2022–2026.** For another year the estimator does not guess: it flags the tariff as
  not verified and leaves income tax, Soli and church tax uncomputed.
- **Form lines: 2022–2025** for the forms below. The 2026 Einkommensteuer-Vordrucke were not yet published on
  2026-12-04, so for 2026 only Anlage EÜR has lines. A 2026 package still lists every value, under "Not mapped to a
  verified line", with the Anlage it belongs to.

### Forms with verified lines (Zeile, Kennzahl)

| Form | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|:-:|:-:|:-:|:-:|:-:|
| Hauptvordruck ESt 1 A | ✓ | ✓ | ✓ | ✓ | – |
| Anlage N | ✓ | ✓ | ✓ | ✓ | – |
| Anlage N-Doppelte Haushaltsführung (from 2023; employer reimbursement line only) | – | ✓ | ✓ | ✓ | – |
| Anlage Vorsorgeaufwand | ✓ | ✓ | ✓ | ✓ | – |
| Anlage Sonderausgaben | ✓ | ✓ | ✓ | ✓ | – |
| Anlage Haushaltsnahe Aufwendungen | ✓ | ✓ | ✓ | ✓ | – |
| Anlage Außergewöhnliche Belastungen | ✓ | ✓ | ✓ | ✓ | – |
| Anlage Kind (childcare costs, Schulgeld) | ✓ | ✓ | ✓ | ✓ | – |
| Anlage KAP | ✓ | ✓ | ✓ | ✓ | – |
| Anlage V | ✓ | ✓ | ✓ | ✓ | – |
| Anlage EÜR | ✓ | ✓ | ✓ | ✓ | ✓ |
| Anlage S, Anlage G | no official PDF (electronic only), so no lines | | | | |

Lines worth knowing about, all verified against the printed forms:

- **Anlage KAP** Zeile 5 (Kz 202 / 402): the application to review the withholding on certain capital income
  (§ 32d Abs. 4 EStG); Zeile 6 (Kz 203 / 403): the declaration of a church member whose banks withheld
  Kapitalertragsteuer but no church tax.
- **Anlage Vorsorgeaufwand** Zeile 12 (Kz 322 / 422): the contributions in Zeile 11 that give no claim to
  Krankengeld; the employer's tax-free subsidy to private health insurance (Nr. 24 b of the wage-tax certificate,
  Kz 361 / 461).
- **Anlage N** commute: the kilometres by car (Kz 112) and, for 2023 to 2025, the kilometres by public transport
  (printed without a Kennzahl). The public-transport kilometres are not mapped for 2022, where the form prints them
  as a column of Zeile 35.
- **Anlage Sonderausgaben** Zeile 4: the church tax withheld by the employer (from the wage-tax certificate) plus
  any church tax you paid directly. Church tax withheld on capital income does not go there.

Not mapped in any year: Anlage S/G (the profit is listed with its Anlage, without a Zeile), Anlage AV (no line for
the contribution amount), Anlage KAP-INV (investment funds), the costs of a doppelte Haushaltsführung (several
lines, no total), Anlage N-AUS, and the own-share lines of a single parent on Anlage Kind. See
`steuerkit/forms/data/SOURCES.md`.

A package is not written if a text field of the return holds something that looks like an identifier (an IBAN, a
Steuer-ID or Steuernummer, a long number, an e-mail address): the CLI prints `nothing written: …` with the field.
Identifiers are typed by you, never carried in the return file.

### What the estimator computes

The estimate follows the order of § 2 EStG, from Einkünfte to the balance against what was withheld. Every step
shows its amount and its legal basis with the source URL.

- **Tested against official results:** the § 32a tariff (Grundtarif and Splittingtarif) and the
  Solidaritätszuschlag reproduce 110 results of the BMF calculator (2022–2026) exactly.
- **Computed from sourced statutory values:**
  - employment income: Arbeitnehmer-Pauschbetrag or itemised Werbungskosten (Entfernungspauschale with its rates
    and cap, actual public-transport costs, Homeoffice-Tagespauschale, Arbeitsmittel, training, travel, union fees
    and others, less employer reimbursements);
  - Progressionsvorbehalt (§ 32b) for wage replacement benefits and treaty-exempt foreign income;
  - Vorsorgeaufwendungen (Altersvorsorge, basic health and care insurance, other insurance within its cap); the
    employer's tax-free subsidy to private health insurance is subtracted from the premiums (§ 10 Abs. 2 Satz 1
    Nr. 1 EStG);
  - Sonderausgaben: church tax, donations, party donations (§ 34g reduction first), first-degree costs, childcare
    costs, Schulgeld, Sonderausgaben-Pauschbetrag;
  - außergewöhnliche Belastungen above the zumutbare Belastung, Behinderten-Pauschbetrag (by Grad der
    Behinderung, or the higher amount for Merkzeichen H, Bl or TBl), the Fahrtkostenpauschale for disabled people
    (§ 33 Abs. 2a EStG, counted with the außergewöhnliche Belastungen) and the Pflege-Pauschbetrag;
  - Entlastungsbetrag für Alleinerziehende; Kinderfreibetrag and BEA-Freibetrag against Kindergeld
    (Günstigerprüfung, § 31);
  - loss year (Verlustfeststellung) and loss carried forward with the Mindestbesteuerung (§ 10d);
  - § 35a reductions; Soli; church tax by Land;
  - capital income: Abgeltungsteuer with Sparer-Pauschbetrag, loss offset, foreign tax credit, and the
    Günstigerprüfung (§ 32d Abs. 6) when requested. For church members the Abgeltungsteuer is reduced by a share of
    the church tax (§ 32d Abs. 1 Satz 3 to 5) and the church tax on it is computed (§ 51a Abs. 2d); the church tax
    the banks withheld is credited against it;
  - a "filing is likely mandatory" note when the figures show a case of § 46 Abs. 2 Nr. 1, 2 or 3a EStG (side income
    or benefits above the limit, tax class VI, a couple with tax class V or VI); the other cases of § 46 are not
    checked;
  - joint vs. separate assessment for a married couple (`estimate --compare`). Separate assessment assumes the joint
    application for the 50/50 split of Sonderausgaben, außergewöhnliche Belastungen and § 35a amounts (§ 26a
    Abs. 2 EStG).
- **With stated simplifications:** listed at the end of every `estimate.md`, for example: amounts kept in cents
  where the Finanzamt rounds to full euros; home-office and commute days assumed not to overlap; a business profit
  taken as receipts minus expenses; child ages from the birth year only; church tax without Kappung, Kirchgeld or
  Land-specific rounding; foreign tax credit per return, not per source; donations only with the GdE-based limit.
- **Only flagged:** see the flags list below and [Limits](#limits). A flag never changes the amounts silently; it
  says what was left out.

Flags come in three levels: *Have a Steuerberater look at this*, *Please check* and *Good to know*. The
Steuerberater flags are:

| Flag | When |
|---|---|
| Value not verified | a statutory value has no sourced entry for the year; the item that needs it is left out |
| Tax not computed | the tariff of the year is not verified (a year outside 2022–2026) |
| Capital income | the capital tax could not be computed; the banks' withholding is taken as final |
| Foreign income (Anlage N-AUS / AUS) | treaty-exempt foreign income: treaty allocation, the 183-day rule and foreign Werbungskosten are not checked |
| Foreign capital income (Anlage KAP) | foreign capital income without German withholding: declare it on Anlage KAP (the foreign tax under the creditable-tax line); the foreign tax credit is simplified and treaty rates are not checked |
| Double household | doppelte Haushaltsführung is not modelled in detail |
| VAT | a business that charges VAT: VAT return, input tax and VAT in the EÜR are not modelled |
| Trade tax | a trade (Anlage G): Gewerbesteuer and its credit (§ 35 EStG) are not modelled |
| Rental income | Anlage V: depreciation (AfA), the split of Werbungskosten and maintenance spreading are not modelled |
| Child allowance transfer | the other parent's allowances are taken as transferred to you; the conditions are not checked |
| Church tax (glaubensverschiedene Ehe) | a joint return with only one church member: no church tax is estimated (shown as 0) and the church tax withheld is taken as final; the Land church-tax law decides what falls on that spouse, and a besonderes Kirchgeld may apply |
| Top tax rate | the zvE reaches the top tariff zone |

Examples of the other two levels (the full set is in `estimate.md`):

- *Please check:* **Loss carry-back.** By law a loss is first carried back to the two previous years (§ 10d Abs. 1
  EStG; the amount is capped), and deducted there before Sonderausgaben and außergewöhnliche Belastungen, even if
  those years owed no tax and the loss is used up without a benefit. The carry-back is waived only on application,
  and then entirely. The estimate assumes that application and shows the whole loss as carried forward; decide
  before filing. Further *check* flags: a church member without a Bundesland, church tax on capital income that
  could not be computed, private health insurance premiums without an employer subsidy entered (or a subsidy above
  the premiums), Riester contributions (the Zulage comparison is not done), and the child-age cases.
- *Good to know:* **Filing is likely mandatory** (§ 46 Abs. 2 Nr. 1, 2, 3a as implemented), loss determination,
  unused deductions, capital losses that remain, and a note that maintenance payments (Unterhalt, Realsplitting),
  pensions, Versorgungsbezüge and the Altersentlastungsbetrag are not modelled.

## Statutory data and verification

- **Every value has a source.** `steuerkit/law/data/params.json` holds each statutory figure per year with its legal
  basis, source URL, retrieval date (2026-12-04) and a verbatim quote from that source; `tariff.json` holds the
  § 32a tariff per year. A key or year without a sourced entry raises `NotVerified`; nothing is filled in from
  defaults or memory. Primary sources are the Bundesgesetzblatt, gesetze-im-internet.de and the
  Bundesfinanzministerium. Exceptions are documented in `steuerkit/law/data/SOURCES.md`, among them historical
  versions of a provision from buzer.de (always with the BGBl reference of the amending act), BMF letters no longer
  hosted by the BMF from their web.archive.org copy, the 2026 Altersvorsorge-Höchstbetrag from a publication of the
  Saxon finance ministry (recomputed from the SV-Rechengrößen), and the Kirchensteuer rates, which cite an undated
  church page (official year-specific confirmation exists only for some Länder and years).
- **Tests check the data.** Every entry must be complete; a numeric value must appear in its own quote (with
  listed, separately checked exceptions); tariff coefficients must appear in the quoted formulas; and the tariff and
  Soli must reproduce all 110 cases of `tests/data/bmf_golden.json`, taken from the BMF calculator
  (bmf-steuerrechner.de), Grundtarif and Splitting, 2022–2026. Some entries also carry
  corroborating sources from Land finance administrations (`corroborating_sources`).
- **Form lines come from the official forms.** `steuerkit/forms/data/<year>.json` maps each value to the Zeile and
  Kennzahl of the official Vordruck, with the label as printed, the PDF's URL and page, and the form version and
  sha256 in `forms.json`. Every line was checked against the PDF page it cites (the Kennzahl next to the printed line
  number; every word of the label on that page), and a few 2024 and 2025 lines are also cross-checked in
  `tests/test_forms.py`. Lines that were only parsed automatically are not included.
- **Adding a year:** follow `steuerkit/law/data/SOURCES.md` (statutory values, golden cases) and
  `steuerkit/forms/data/SOURCES.md` (form lines). Never copy a value or a line number from the previous year.

## Commands

Global options come before the command: `-c/--config PATH` (default `config.yaml`) and `--year YEAR` (default:
`tax_year` in the config).

| Command | What it does |
|---|---|
| `python -m steuerkit init` | write `config.yaml` from `config.example.yaml` |
| `python -m steuerkit advise [--rounds N] [--no-questions]` | analyse all years and statements; write `work/advice.md` (model) |
| `python -m steuerkit --year Y ingest [--fresh]` | read `input/Y/` into `work/Y/ledger.json` with cited facts (model) |
| `python -m steuerkit --year Y review [--plan FILE] [--threshold X]` | confirm, reject or edit facts; answer open questions |
| `python -m steuerkit --year Y intake [--out FILE]` | build `work/Y/return.yaml` from the confirmed facts and your answers |
| `python -m steuerkit estimate RETURN.yaml [--compare] [--out FILE]` | estimate the income tax; `--compare` joint vs. separate (joint returns) |
| `python -m steuerkit package RETURN.yaml [--target elster\|generic\|taxfix\|all] [--out DIR]` | write filing packages (default target `elster`, default folder `work/<year>/package`) |
| `python -m steuerkit demo [--out DIR] [--persona NAME]` | offline demo on synthetic data |
| `python -m steuerkit doctor` | Taxfix adapter: check the Appium/WebDriverAgent connection to the iPhone |
| `python scripts/phone.py …` | Taxfix adapter: guarded phone runner ([Driving the phone](#driving-the-phone)); with a wheel install `python -m steuerkit.adapters.taxfix.phone …` |

A typical year:

```bash
python -m steuerkit --year 2025 ingest
python -m steuerkit --year 2025 review --plan work/2025/precheck.md
python -m steuerkit --year 2025 intake
python -m steuerkit estimate work/2025/return.yaml --out work/2025/estimate.md
python -m steuerkit package work/2025/return.yaml            # Mein ELSTER package in work/2025/package/elster/
```

### The return file

`return.yaml` is the tool-neutral return: one assessment year, one person (`filing: single`) or a married couple
or registered partners (`filing: joint`, persons A and B). Amounts are euros for the whole year, entered as
positive numbers; fields left out mean "nothing to declare". Unknown keys are an error. A single employee:

```yaml
year: 2025
filing: single
land: BE                      # Bundesland code; sets the church tax rate
persons:
- id: A
  church_member: false
  employments:                # one entry per Lohnsteuerbescheinigung
  - employer: Muster GmbH
    tax_class: 1
    gross_wage: 52000.00
    wage_tax: 8100.00
    pension_employer: 4836.00
    pension_employee: 4836.00
    health_employee: 4446.00
    care_employee: 1248.00
    unemployment_employee: 676.00
  work_expenses:              # leave out to use the Arbeitnehmer-Pauschbetrag
    commute_days: 190
    commute_km: 18            # shortest road distance, one way
    homeoffice_days: 40
    work_equipment: 600.00
    union_fees: 180.00
```

A person can also have `wage_replacement`, `capital`, `businesses`, `rentals`, insurance and pension fields,
`disability_degree` and `loss_carryforward`; the return can have `children`, `household` (§ 35a), `special`
(church tax, donations) and `extraordinary`. Each field is documented in `steuerkit/model.py`. The file has no
fields for identifiers (Steuer-ID, Steuernummer, IBAN), addresses or birth dates (children have a `birth_year`
only); keep free-text fields such as `employer` and `label` free of anything else personal.

## Filing targets

`package` writes one folder per target under `--out` (default `work/<year>/package/`). Every package opens with a
short disclaimer, includes an `estimate.md` and reminds you that you submit yourself.

### Mein ELSTER (default)

`elster/` holds:

- `README.md`, the fill-in guide:
  - **Steps:** log in to your own Mein ELSTER account; start the Einkommensteuererklärung of the year; optionally use
    the Belegabruf (vorausgefüllte Steuererklärung) and compare its values with the package; choose the listed
    Anlagen; enter the values Anlage by Anlage and read them back.
  - **One table per Anlage** (per person where the Anlage is filed per person): Zeile, Kennzahl, the field as
    printed on the form, the value, the person, and the field of `return.yaml` it came from. Where another line may
    fit (for example the two Homeoffice lines from 2023), a note names it.
  - **Not mapped to a verified line:** values that belong in the return but have no verified line in that year (for
    example the profit on Anlage S, or every value except the EÜR in 2026), with the Anlage to look for.
  - **You type these yourself:** Steuer-ID and Steuernummer, name, birth date, address, religion, marital status,
    IBAN and account holder, each child's details, employer details. The package never contains them.
  - **Check before sending:** compare Mein ELSTER's own preview calculation with the estimate; check that nothing is
    entered twice (for example a value from the Belegabruf typed again).
- `lines.csv`, `lines.json`: the mapped lines, one row each (year, form, Zeile, Kz, person, label, value, source
  field), for your own checks.
- `estimate.md`: the estimate, with the joint vs. separate comparison for a joint return.

Mein ELSTER uses the same Anlagen, Zeilen and Kennzahlen as the printed Vordrucke. No documented file import for a
complete return was found for Mein ELSTER, so the values are typed.

### Commercial tax software (generic)

`generic/entry-sheet.md` groups the values by topic (job, commuting, home office, insurance, children, capital
income, household services, donations, extraordinary costs, self-employment, renting), in plain language, each
with the official Anlage / Zeile / Kennzahl as a cross-reference. It is meant for products such as WISO Steuer,
CHECK24 Steuer or SteuerGo. It was **not tested against any of them**: they ask in their own order and words and may
compute differently. None of them documents a file import for this data (as checked on 2026-12-04), so you type the
values yourself.

### Taxfix adapter (optional)

`taxfix/entry-sheet.md` lists the return in the order of the Taxfix app's screens (About you, Job with one payslip
entry per wage-tax certificate, Income, Self-employed, Education, Expenses, Personal details), with Taxfix's field
rules: free text at most 30 characters, whole-euro fields that drop the cents, amounts as typed (`663,30`). Taxfix
changes its screens, so the sheet names topics, not exact screen texts. You type the values by hand, or with the
guarded phone runner below. The PLAYBOOK's [Taxfix adapter section](PLAYBOOK.md#taxfix-adapter) has the procedure
and the lessons about the app's behaviour.

#### Driving the phone

`scripts/phone.py` drives the real Taxfix app on your iPhone; it is the only way steuerkit touches the phone. It
runs **one command or one batch at a time**, so whoever enters the data looks at the screen between steps. With a
wheel install (`pip install`) `scripts/phone.py` is not there (it is in the repository only); the same runner is
`python -m steuerkit.adapters.taxfix.phone …`, with the same commands:

```bash
python scripts/phone.py screen [--shot]          # numbered element list (+ screenshot)
python scripts/phone.py shot                     # element list + screenshot
python scripts/phone.py tap 7                    # tap element [7] of the last screen
python scripts/phone.py tapt "Weiter"            # tap the element with this text
python scripts/phone.py select "Option A" "Option B"
python scripts/phone.py type 4 "663,30"          # type into field [4]
python scripts/phone.py typet "Bruttoarbeitslohn" "663,30"   # type into the field below a label
python scripts/phone.py tapxy 196 700            # tap a point (guarded like tap)
python scripts/phone.py dragxy 200 600 200 300   # drag (both ends guarded)
python scripts/phone.py scroll down|up
python scripts/phone.py back
python scripts/phone.py hidekb                   # presses the keyboard's Fertig/Done/Return key
python scripts/phone.py alert accept|dismiss [label]   # on a payment/submit alert only: alert dismiss Abbrechen
python scripts/phone.py do "tap 3; type 5 663,30; tapt Weiter; screen"   # batch
python scripts/phone.py close                    # end the Appium session
```

- `-c/--config PATH` selects the config file (default: `config.yaml` in the current directory). State (last screen,
  Appium session, screenshots) is kept in `<work>/phone/`. Run `python scripts/phone.py` without arguments for the
  command list.
- Every tap, typing, blind tap, drag and alert passes the guardrails below. `scroll`, `back` and `hidekb` press no
  control of the app and are not checked; but `hidekb` presses the keyboard's Fertig/Done/Return key, which in some
  apps also confirms the current field. The runner re-reads the live screen before each acting step. A refusal or a driver error stops the batch; you then
  do that step yourself on the phone. List the screen (`screen`) before using ids from it.
- Device layer: `steuerkit/adapters/taxfix/device/base.py` defines a `Driver` protocol. `IOSAppiumDriver` drives the
  real iPhone through Appium XCUITest/WebDriverAgent; `FixtureDriver` replays synthetic screens offline (demo and
  tests). Another driver, for example Playwright against a web version, could implement the same protocol.
- Check Taxfix's terms of use before automating the app.

#### Guardrails enforced by code

Every tap, typing, blind tap, drag and alert passes these checks before it reaches the device
(`steuerkit/adapters/taxfix/guardrails.py`, `steuerkit/adapters/taxfix/phone.py`). `scroll` and `back` press no
control and are **not** checked; neither is `hidekb`, which presses the keyboard's Fertig/Done/Return key (in some
apps that also confirms the current field).

| Risk | What happens |
|---|---|
| Submitting, sending, filing and payment | A tap or typing target, a `tapxy` point or either end of a `dragxy` whose visible label or value matches a stop term (German and English) is refused. The terms cover submitting (*Abgeben*, *Zur Abgabe vorbereiten*, *Submit*, *Prepare for submission*), sending and filing (*Senden*, *(Ab/Ver)schicken*, *Steuererklärung abschließen / übertragen / fertigstellen*, *An das Finanzamt übertragen*, *File now*, *… and file*, a bare *File*), payment and checkout (*Weiter zur Zahlung*, *Zur Kasse*, *Continue to payment*, a bare *Zahlung* / *Payment*, *Zahlung* or *payment* with a verb such as *bestätigen* / *confirm*, *… und zahlen* at the end, *… € zahlen*), buying, subscriptions and plans (*Abonnement*, *subscription*, *trial*, *upgrade*, *freischalten* / *unlock*, choosing a plan, Tarif or Paket, *Premium holen* / *get premium*), *Face ID* / *Touch ID*, irreversible steps (*nicht rückgängig* / *cannot be undone*), removing and deleting (*Entfernen*, *Remove*, *löschen*), consent and declarations (*Ich stimme zu*, *Vollmacht*, *AGB akzeptieren*, *I confirm/declare/agree …*) and logging out. Labels are Unicode-normalised before matching, so zero-width characters and non-breaking spaces don't hide a term. Internal accessibility names (e.g. `answer::submit`) and text inputs are deliberately not stops. |
| Price buttons and icons | A tap on a control showing a euro price (an amount with cents, or *für / for <amount>*) is refused, as is a blind tap next to one. A tap on a control without text of its own (an icon, such as a chevron) next to a stop label is refused, because the icon would trigger the same action. |
| The live screen | Before every acting step (`tap`, `tapt`, `select`, `type`, `typet`, `tapxy`, `dragxy`, `alert`) the runner re-reads the live screen and checks it, so a batch can't tap something that appeared after an earlier step. Ids in `tap N` / `type N` refer to the screen you last listed with `screen`; the runner finds that element again on the live screen and refuses with "the screen changed since [N] was listed; run screen" if it isn't there. While an alert is open, taps and typing are refused; handle the alert first. A driver error also stops the batch, and the screen is always re-read at the end. |
| Alerts | A named button must exactly match one of the alert's buttons (`alert dismiss Zurück` is refused when the button reads *Zurück zur Zahlung*), and a button whose label matches a stop term is refused. On an alert whose text is about submitting, paying or deleting, or whose text can't be read, only a press of an explicit cancel button is allowed, e.g. `alert dismiss Abbrechen` (cancel terms: Abbrechen, Cancel, Nein, No, Zurück, Back, Nicht jetzt, Not now, Später, Later, Schließen, Close, Nicht erlauben, Don't allow; configurable as `guardrails.cancel_terms`). A plain `alert dismiss` or `alert accept` is refused there, because a plain dismiss presses a button by position and with three or more buttons that need not be Cancel. Harmless alerts (e.g. a notification permission prompt) can be accepted or dismissed. |
| IBAN, BIC, Steuer-ID, Steuernummer, Kontonummer, passwords, PINs/TANs, codes, e-mail | Typing into such a field is refused. The field counts as sensitive by its label (German or English, e.g. *Tax ID*, *Tax number*, *Account number*, *Bank account*), also when the label sits to the left on the same row, when it is an accessible text container (type *Other*), when it is a question further up with nothing in between, or when its internal name says so (e.g. `field_iban_value`); secure text fields too. **You** type those on the phone. |
| Identifiers inside what is typed | A value is refused, in any field and also inside other text (*"Steuer-ID 12345678901"*, *"Konto DE89 …"*), if it contains an IBAN (any country, with the ISO 13616 checksum; any case, spaces, dashes or other separators), a Steuer-ID, a Steuernummer, any number of 10 or more digits (spaces, dashes, underscores, dots and slashes between groups don't hide it) or an e-mail address. Amounts (*41250,00*, *1.234,56*) and dates pass. Control characters (newline, tab, WebDriver key codes) are never typed. |
| A refused step in a batch | The rest of the batch is not run, and the refusal is printed first. |
| Wiping app data | The Appium session runs with `noReset: true`, so Taxfix is never reinstalled or cleared. `device.extra_capabilities` can't override safety settings (`noReset`, `fullReset`, `autoAcceptAlerts`, `autoDismissAlerts`, `bundleId`, `udid`): starting the session fails with an error. |

Known over-refusals (the guard errs on the side of stopping; you do that step by hand): an English deductions row
containing *subscription*, a label ending in *… und Zahlen*, a tappable summary row that shows an amount with cents,
and a list of numbers whose digits total 10 or more.

Configuration under `guardrails:` in `config.yaml` (defaults in `steuerkit/config.py`): `extra_stop_terms`,
`extra_sensitive_field_terms` and `extra_sensitive_value_patterns` **add** to the defaults; use these. `stop_terms`,
`sensitive_field_terms` and `sensitive_value_patterns` **replace** the defaults (rarely wanted), and `cancel_terms`
sets the cancel buttons allowed on a risky alert. Unknown keys anywhere in `config.yaml` are an error that names the
key.

#### Procedure, not code

These controls are how the workflow is meant to be used. No code enforces them:

- The entry sheet is the only source of what is typed into Taxfix. The code does **not** check typed numbers
  against your ledger or your return file.
- Every typed value is read back on screen (`phone.py screen`) and compared with the entry sheet.
- Review 1 (every Taxfix summary against the entry sheet and certificates) and review 2 (an independent compliance
  check) happen before submission.
- You log in, handle Face ID, and stop at the result screen. Nobody but you taps "Prepare for submission", chooses a
  plan, submits or pays. (The code refuses those controls when their label matches a stop term; the procedure
  covers whatever a future app version labels differently.)
- Don't scroll, drag or swipe on plan or payment screens. `scroll`, `back` and `hidekb` are not guarded, and a drag
  over a price card can select it. `hidekb` presses the keyboard's Fertig/Done/Return key, which in some apps also
  confirms the field.
- No ELSTER import, bank linking or uploads into Taxfix.

#### Mac and iPhone setup (phone runner only)

**Why a real iPhone and not the Xcode Simulator:**

- The Simulator only runs apps built from source. Taxfix is an App Store binary, iPhone-only, with no Mac build.
- iPhone Mirroring would let a Mac control the phone, but Apple has it switched off in the EU.
- **XCUITest** (Apple's UI-testing framework) can attach to *any* installed app by bundle id. Appium's XCUITest
  driver builds a small test runner (WebDriverAgent) with Xcode, installs it on your phone and exposes the app's
  accessibility tree. `phone.py` sees real buttons and fields, not just pixels, so it acts by element and gets
  reliable taps and readable field values.

**Steps:**

1. **iPhone:** connect by USB, tap *Trust*, enable *Settings → Privacy & Security → Developer Mode* (the phone
   restarts). While working, set Auto-Lock to *Never* and keep the phone plugged in.
2. **Tools:** `scripts/setup_mac.sh`. It checks Xcode, installs Appium and the XCUITest driver, creates `.venv`, runs
   the tests, lists your device UDID and writes `config.yaml`.
   *On an iOS beta? You need the matching Xcode beta.*
3. **Signing WebDriverAgent:** in Xcode → Settings → Accounts, add your Apple ID (a free Personal Team works, but its
   profiles expire after 7 days, so you rebuild by re-running `doctor`). Put your Team ID in `device.xcode_org_id`
   and a unique `device.wda_bundle_id` (e.g. `com.<you>.WebDriverAgentRunner`).
   If automatic signing fails, run `appium driver run xcuitest open-wda`, select your team for
   *WebDriverAgentRunner*, set the same bundle id, and run *Product → Test* once on the phone. Then trust the
   developer on the phone: *Settings → General → VPN & Device Management*.
4. **Bundle id:** `scripts/find_bundle_id.sh <UDID>`. The default `de.taxfix.Taxfix` comes from a third-party
   listing, so confirm it here.
5. **Check:** start `appium` in one terminal, then run `python -m steuerkit doctor` in another. It checks the
   Appium/WebDriverAgent connection, prints Taxfix's current screen as a numbered element list and saves a
   screenshot under `work/`.

## `advise`: across all your years

```bash
python -m steuerkit advise                   # intake → analysis → your answers → re-analysis → work/advice.md
python -m steuerkit advise --no-questions    # analyse only; questions are listed in advice.md
```

1. **Profile (once).** It asks for the facts that decide which years matter: when you registered in Germany, your
   first degree and whether it was completed, any German study period, jobs, which years already have a return or a
   Bescheid, and yes/no flags (foreign accounts, support for relatives, scholarship, blocked account, study loan,
   job move). Saved to `work/profile.json`, or set in `config.yaml → profile:`.
2. **Code computes the dates.** Per year: residency (full, partial, none), study status, the voluntary-return
   deadline (4 years) and the loss-determination window (7 years if no Bescheid exists). Deadlines within 60 days
   are marked **URGENT**.
3. **Code reads every bank statement of every year** (`steuerkit/advise/signals.py`): detectors for blocked-account
   payouts, transfers abroad, university fees, salary months per employer, job-search costs, donations, foreign
   brokers, tax-office refunds and more, plus checks for employer-reimbursed costs and costs booked in the wrong
   year.
4. **The model analyses** the profile, the year table, the signals and your existing ledgers against a **sourced
   rulebook** (`steuerkit/advise/knowledge.py`), and returns savings, things you must declare, challenged items and
   up to 12 questions, each finding with its evidence and rule. The rule texts take every statutory figure from
   `steuerkit.law`.
5. **Your answers go where they belong:** amounts for one year become confirmed facts in that year's ledger;
   situation answers update the profile. Then it re-analyses.

`work/advice.md` gives a year-by-year plan (file / file to record the loss / not needed / too late, each with its
deadline), the findings, the rules used and the commands for each year to file. Answered questions are not asked
again.

**Rulebook areas** (each rule marked *settled* or *arguable*): study (second degree, loss carryforward, the 7-year
loss window), arriving (foreign income before arrival, costs before moving, blocked account), working (Werkstudent
refunds, first job mid-year, job move, job search, work expenses), abroad (foreign capital income, support for
relatives abroad) and guards (language courses, payment-year rule § 11 EStG, reimbursements and scholarships), plus
short general rules for self-paid medical costs, household services (§ 35a), donations and wage-replacement benefits.
Some rules also note how the Taxfix app handles the case. The rulebook was built for people who arrived in Germany,
study or start a first job, and has no rules for, among others, children, rental income, a business or investment
funds. The rulebook was last checked against its sources in November 2026.

**Country presets.** `profile.home_country` selects a preset in `steuerkit/countries.py`, which adds home-country
patterns to the statement detectors (banks, remittance channels, airlines, platforms, education lenders) and a few
sourced facts to the analysis (for example the BMF country group for support payments). One preset ships today:
**India**. Without a preset only the generic detectors are used; everything else works the same.

## Inputs

- **Layout:** one folder per tax year, `input/<year>/documents` and `input/<year>/statements`. `paths.documents` and
  `paths.statements` in `config.yaml` take a `{year}` placeholder. `advise` reads the statements of every year
  folder.
- **Documents:** Lohnsteuerbescheinigung(en), invoices, Spendenbescheinigungen, Nebenkostenabrechnung (§ 35a
  lines), insurance certificates, the broker's Jahressteuerbescheinigung, Leistungsbescheide. PDF, JPG/PNG/HEIC
  (HEIC is converted with macOS's built-in `sips`; elsewhere convert it to JPEG first), TXT or EML (headers and body
  are read; attachments are only listed by name, so save them as separate files). Byte-identical duplicates are
  skipped.
- **Statements:** bank exports as CSV (German bank formats such as ING, DKB, Sparkasse and N26 are recognised),
  XLSX or PDF. Only bookings in the tax year are classified. A booking that matches a receipt (same amount, ±21
  days) is merged into the receipt.
- **Profile-aware:** `ingest` knows your profile for that year (second degree, blocked account, support payments …)
  and files study costs under *Studienkosten* instead of ignoring them.
- **`config.yaml → user_facts`:** facts no document holds (commute distance, office and home-office days, commute
  mode, marital status); `year:` limits a fact to one tax year.
- **Review plan:** `review --plan work/<year>/precheck.md` applies a table of `| id | label | value | do | reason |`
  rows (`do` = confirm / reject / `edit → value` / skip) in one go after a single `Apply these N decisions? [y/N]`.
  A row applies only if its id exists, the fact is still proposed and the value matches the ledger. Your own facts
  are never touched.
- **Question answers:** `work/<year>/question-answers.yaml` (a list of `{q, status: answered|skip, a}`) pre-answers
  the questions `ingest` raised; `review` resolves every matching open question from it.
- Re-running `ingest` keeps every review decision and only adds what's new; `--fresh` starts over.

## Files

| Path | What |
|---|---|
| `steuerkit/cli.py` | the commands |
| `steuerkit/model.py` | the tool-neutral return (`return.yaml`) |
| `steuerkit/ingest/`, `steuerkit/review.py`, `steuerkit/plan.py`, `steuerkit/questions.py` | cited ledger from documents and statements; review, review plans, question answers |
| `steuerkit/bridge.py`, `steuerkit/intake.py` | confirmed ledger facts → return; the guided intake |
| `steuerkit/estimate/` | the deterministic estimate and its markdown report |
| `steuerkit/law/` | sourced statutory values and the § 32a tariff (`data/SOURCES.md`) |
| `steuerkit/forms/` | verified form lines per year (`data/SOURCES.md`) |
| `steuerkit/adapters/` | filing packages: `elster.py`, `generic.py`, `taxfix/` (entry sheet, guardrails, phone runner, device drivers) |
| `steuerkit/advise/`, `steuerkit/countries.py` | cross-year analysis, statement detectors, rulebook; country presets |
| `steuerkit/llm.py` | model backends: `claude` CLI or Anthropic API |
| `steuerkit/demo/` | the offline demo, its personas and synthetic fixtures |
| `scripts/phone.py`, `scripts/setup_mac.sh`, `scripts/find_bundle_id.sh` | Taxfix adapter: phone runner, Mac setup, bundle id |
| `PLAYBOOK.md`, `templates/` | the full procedure and templates for its working files |
| `tests/` | unit and integration tests, all offline |

## Models, cost, privacy

- **Which commands call a model:** `ingest` and `advise`. `review`, `intake`, `estimate`, `package`, `demo`,
  `doctor` and `scripts/phone.py` make no model call.
- `extract_model` (default `claude-opus-5-5`) reads documents and classifies bookings; results are cached by file
  hash, so re-runs are free. `advise_model` (default `claude-opus-5-5`) runs the cross-year analysis.
  `max_parallel` (default 4) is how many model calls `ingest` runs at once; results are merged in file order.
- **No API key needed by default.** `llm.backend: claude_code` runs every call through the `claude` CLI you are
  logged in to (with tools, MCP servers, plugins and settings switched off, and the answer forced into a JSON
  schema), so usage counts against that account. `llm.backend: api` calls the Anthropic API with
  `ANTHROPIC_API_KEY` instead.
- **Privacy:** for `ingest` and `advise`, your documents and statement lines are sent to the model provider
  (Anthropic) by either backend. Everything else runs on your machine. `input/` and `work/` are gitignored;
  `work/phone/` can hold screenshots of your tax data, so treat it like the documents.

## Limits

- **Phone runner tested only offline in this version.** Its guard rules (live re-read, identity matching, price
  rule, stop terms, identifier scan) are tested against synthetic screens; they have not yet run against the
  real Taxfix app on a device. Use `--shot`, read every screen, and expect to adjust stop terms.
- **Not modelled by the estimator** (flagged where it applies): maintenance payments (Unterhalt, § 33a Abs. 1;
  Realsplitting), pensions, Versorgungsbezüge and the Altersentlastungsbetrag, Gewerbesteuer and its credit (§ 35
  EStG), VAT, depreciation and the details of rental income, the details of a doppelte Haushaltsführung, the
  Ausbildungsfreibetrag (§ 33a Abs. 2), the Riester Zulage comparison (nothing is deducted for Riester), and the
  conditions of a child-allowance transfer. Church tax is computed without Kappung and Kirchgeld, and not at all for
  a joint return with only one church member (glaubensverschiedene Ehe). A loss carry-back (§ 10d Abs. 1) is not
  computed: the estimate assumes you waive it, which is possible only on application and then for the whole
  carry-back ("insgesamt", § 10d Abs. 1 Satz 6 EStG).
- **Absent, not even flagged:** investment funds (Anlage KAP-INV, Vorabpauschale, Teilfreistellung) are neither
  modelled nor mapped to a line; the own-share lines of a single parent on Anlage Kind are not used. Enter such
  items in your frontend by hand.
- **Forms:** no lines for 2026 except Anlage EÜR (the 2026 Vordrucke were not yet published on 2026-12-04), none for
  Anlage S/G, AV, N-AUS and KAP-INV. Anlage Kind covers childcare costs and Schulgeld; the child's details are typed
  by you. The public-transport kilometres on Anlage N are not mapped for 2022.
- **No check of a finished return for unclaimed deductions.** Nothing deterministic compares a completed return with
  what you might still claim. `intake` asks a fixed set of questions and the bank-statement detectors in `advise`
  are code, but the opportunity analysis in `advise` is done by a model against the rulebook, whose scope is
  limited (see [`advise`](#advise-across-all-your-years)).
- **Model output is checked, not trusted:** every ingested fact cites its source and waits for your review; the
  advice is a starting point with its evidence, not a decision.
- **Frontends:** the generic sheet was not tested against WISO Steuer, CHECK24 Steuer or SteuerGo. Taxfix changes its
  screens; read every screen and update the entry sheet and the stop terms when it does.
- **Phone runner:** stop terms match labels. A stop term can match a harmless control (for example a crypto row
  labelled *Purchase and sale*, or *Eingabe löschen*; then you do that step by hand), and an app update can rename a button so that a stop term no longer matches; stopping at the result screen
  stays part of the procedure. Add new labels to `guardrails.extra_stop_terms`.
- The rulebook was last checked against its cited sources in November 2026. *Arguable* items have no clear ruling.
  For a large loss carryforward, support payments abroad, foreign income, a business or rental property, or a year
  that already has a Bescheid, an appointment with a Steuerberater or a Lohnsteuerhilfeverein is worth it.

## Contributing

- **Sources are required.** A statutory value needs its legal basis, an official source URL, the retrieval date and
  a verbatim quote (`steuerkit/law/data/SOURCES.md`); a form line needs the official PDF, page and printed label
  (`steuerkit/forms/data/SOURCES.md`). Never enter a value from memory or a secondary summary; leave an unverified
  value out.
- **Rulebook** changes (`steuerkit/advise/knowledge.py`): cite the law, ruling or official guidance, and mark the
  rule *settled* or *arguable*.
- **Country presets** (`steuerkit/countries.py`): append a `CountryPreset` with home-country banks, remittance
  channels, airlines, platforms, university payees, currency and currency spellings. Facts the analysis presents as
  facts (country group, withholding tax) need a source: the BMF Ländergruppeneinteilung, the double-tax treaty.
- Run the tests before a pull request: `pip install -e '.[dev]' && pytest`. They run offline.
- Because the project is licensed for noncommercial use and the licensor also grants commercial licenses,
  contributions are accepted only if you agree that the licensor may distribute them under both. Say so in the pull
  request.
- **Synthetic data only.** Never put real documents, statements, identifiers or screenshots in issues, fixtures or
  tests; use synthetic data like `steuerkit/demo/fixtures/`.

## License and commercial use

This project is **source-available, not open source**: it is licensed under the
[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)
(SPDX `PolyForm-Noncommercial-1.0.0`), full text in [LICENSE](LICENSE). It is not an OSI-approved license.

In plain words (the LICENSE text is what counts):

- **Free for noncommercial use.** Anyone may use, copy, change and share it for a noncommercial purpose, for example to prepare your own or your household's tax return, to study it, or in a charity, school, public research body or government institution.
- **Commercial use needs a commercial license.** That covers, for example, offering it as a hosted service (SaaS), selling it or a product built on it, using it in a tax-preparation, bookkeeping or advisory business, or any other use for a business purpose. Ask for written permission or a commercial license: Kunal Gehlot <Kunal.gehlot@rwth-aachen.de>.
- Keep the `Required Notice:` lines from LICENSE in every copy you pass on.

Dependencies (checked for the macOS wheels current in December 2026): the Python packages are under permissive licenses (MIT, BSD, Apache-2.0, PSF, MIT-CMU) or MPL-2.0 (`certifi`); the native libraries bundled in the Pillow and cryptography wheels are permissive or public domain (FreeType is used under its FreeType License option). HEIC photos are converted with the operating system's tool rather than a GPL-licensed plugin. If you add a dependency, check its bundled libraries too, not only its package metadata.
