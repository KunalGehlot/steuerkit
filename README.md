# steuerkit

A toolkit for preparing your own German income-tax return for the **Taxfix iPhone app** from your own documents and bank statements, with you in control at every step:

- `advise` looks across all your years: which returns are worth filing, which deadlines run, what you may save and what you must declare.
- `ingest` reads one year's documents and statements into a ledger where every fact cites its source (page and quote, or bank booking).
- `review` lets you confirm, reject or edit every fact and answer open questions.
- You write an **entry sheet** for Taxfix and enter it by hand, or step by step with `scripts/phone.py`, which drives the real app on your iPhone under deterministic guardrails.
- You read everything back, review it, and **submit and pay yourself**.

> **Disclaimer.**
> - This project is not affiliated with, endorsed by or sponsored by Taxfix SE. "Taxfix" is a trademark of its owner and is used here only to name the app this tool works with. Check Taxfix's terms of use before automating the app.
> - It is not tax advice, and it provides no *Hilfeleistung in Steuersachen* within the meaning of the Steuerberatungsgesetz (StBerG, §§ 1–3). It is a tool for preparing your **own** return, and you are responsible for what you submit. For complex cases, consult a Steuerberater or a Lohnsteuerhilfeverein.
> - The built-in rulebook may be out of date.
> - The software is provided "as is", without warranty of any kind (see [License](#license-and-commercial-use)).

## Try it offline

No iPhone, no Appium, no API key, no model call and no `config.yaml` needed:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
python -m steuerkit demo            # output in work/demo/ (or --out DIR)
```

The demo runs on synthetic data for a fictional person:

1. **advise, deterministic part:** the per-year table (residency, study status, deadlines) and the bank-statement signals, plus a **canned, clearly labelled** example analysis rendered into an `advice.md`. No model is called.
2. **review:** a review plan applied to a synthetic ledger.
3. **phone runner:** the real `phone.py` command runner against an offline fixture driver with synthetic Taxfix-like screens. Normal taps and typing pass. Submit and pay taps, an IBAN field, a blind tap or drag next to a submit button, a plain `alert accept` and a plain `alert dismiss` on the payment alert, and a stale-screen batch (`tapt Weiter; tapt Weiter` landing on the summary) are refused. `alert dismiss Abbrechen` on the payment alert is allowed.

The command exits non-zero if any expected outcome does not happen. The output folder is recreated on every run; a folder that is not a previous demo output is left alone.

## How it works

```
profile (intake)  ─┐
statements of     ─┼─► advise ─► work/advice.md: year plan, deadlines, savings,
every year         │   code: residency, deadlines,     obligations, questions ─► your answers
                  ─┘   statement signals
                       LLM: analysis against a sourced rulebook

per tax year Y:
input/Y/documents  ─┐
input/Y/statements ─┼─► ingest ─► work/Y/ledger.json ─► review ─► confirmed facts
config.yaml        ─┘   LLM reads,  (every fact cited)    you: y / n / edit,
  user_facts            cites page + quote                  or --plan precheck.md

confirmed facts ─► work/Y/taxfix-entry.md ─► Taxfix on the iPhone ─► read-back, ─► you submit
                   (entry sheet: the only     by hand, or              review 1,      and pay
                    source of what is typed)  scripts/phone.py          review 2
                                              under guardrails
```

The full procedure, with templates for its main files in `templates/`, is in [PLAYBOOK.md](PLAYBOOK.md).

## Guardrails

### Enforced by code (`scripts/phone.py`)

Every tap, typing, blind tap, drag and alert passes these checks before it reaches the device (`steuerkit/adapters/taxfix/guardrails.py`, `steuerkit/adapters/taxfix/phone.py`). `scroll`, `back` and `hidekb` press no control and are **not** checked.

| Risk | What happens |
|---|---|
| Submitting (including *Zur Abgabe vorbereiten* / *Prepare for submission*), sending or filing (*Senden*, *Send*, *File now*), paying and checkout steps (*Weiter zur Zahlung*, *Zur Kasse*, *Continue to payment*, *… € zahlen*), buying, subscriptions, trials and upgrades, removing (*Entfernen*, *Remove*), consent and declarations (*Ich stimme zu*, *Vollmacht*, *AGB akzeptieren*, *I confirm/declare/agree …*), deleting, logging out | A tap or typing target, a `tapxy` point or either end of a `dragxy` whose visible label or value matches a stop term (German and English) is refused, including a blind point next to such a control. Labels are Unicode-normalised before matching, so zero-width characters and non-breaking spaces don't hide a term. Internal accessibility names (e.g. `answer::submit`) and text inputs are deliberately not stops. |
| The live screen | Before every acting step (`tap`, `tapt`, `select`, `type`, `typet`, `tapxy`, `dragxy`, `alert`) the runner re-reads the live screen and checks it, so a batch can't tap something that appeared after an earlier step. Ids in `tap N` / `type N` refer to the screen you last listed with `screen`; the runner finds that element again on the live screen and refuses with "the screen changed since [N] was listed; run screen" if it isn't there. While an alert is open, taps and typing are refused; handle the alert first. A driver error also stops the batch, and the screen is always re-read at the end. |
| Alerts | A named alert button whose label matches a stop term is refused. On an alert whose text is about submitting, paying or deleting, or whose text can't be read, only a press of an explicit cancel button is allowed, e.g. `alert dismiss Abbrechen` (cancel terms: Abbrechen, Cancel, Nein, No, Zurück, Back, Nicht jetzt, Not now, Später, Later, Schließen, Close, Nicht erlauben, Don't allow; configurable as `guardrails.cancel_terms`). A plain `alert dismiss` or `alert accept` is refused there, because a plain dismiss presses a button by position and with three or more buttons that need not be Cancel. Harmless alerts (e.g. a notification permission prompt) can be accepted or dismissed. |
| IBAN, BIC, Steuer-ID, Steuernummer, Kontonummer, passwords, PINs/TANs, codes, e-mail | Typing into such a field is refused (by label, German or English: *Tax ID*, *Tax number*, *Account number*, *Bank account*; a label to the left of a field on the same row counts; secure text fields too). So is typing a value that looks like an IBAN (any case, with spaces, dashes or an "IBAN" prefix), a Steuer-ID, a Steuernummer (including 10 to 13 digit tax numbers) or an e-mail address. **You** type those on the phone. |
| A refused step in a batch | The rest of the batch is not run, and the refusal is printed first. |
| Wiping app data | The Appium session runs with `noReset: true`, so Taxfix is never reinstalled or cleared. `device.extra_capabilities` can't override safety settings (`noReset`, `fullReset`, `autoAcceptAlerts`, `autoDismissAlerts`, `bundleId`, `udid`): starting the session fails with an error. |

Configuration under `guardrails:` in `config.yaml` (defaults in `steuerkit/config.py`): `extra_stop_terms`, `extra_sensitive_field_terms` and `extra_sensitive_value_patterns` **add** to the defaults; use these. `stop_terms`, `sensitive_field_terms` and `sensitive_value_patterns` **replace** the defaults (rarely wanted), and `cancel_terms` sets the cancel buttons allowed on a risky alert. Unknown keys anywhere in `config.yaml` are an error that names the key.

### Procedure, not code

These controls are how the workflow is meant to be used. No code enforces them:

- The entry sheet `work/<Y>/taxfix-entry.md` is the only source of what is typed into Taxfix. The code does **not** check typed numbers against your ledger.
- Every typed value is read back on screen (`phone.py screen`) and compared with the entry sheet.
- Review 1 (every Taxfix summary against the entry sheet and certificates) and review 2 (an independent compliance check) happen before submission.
- You log in, handle Face ID, and stop at the result screen. Nobody but you taps "Prepare for submission", chooses a plan, submits or pays. (The code refuses those controls when their label matches a stop term; the procedure covers whatever a future app version labels differently.)
- Don't scroll, drag or swipe on plan or payment screens. `scroll`, `back` and `hidekb` are not guarded, and a drag over a price card can select it.
- No ELSTER import, bank linking or uploads into Taxfix.

## Setup

### Without a phone: advise, ingest, review

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
python -m steuerkit init            # writes config.yaml from config.example.yaml
```

The model calls go through the `claude` CLI you are logged in to (run `claude` once and log in), or through the Anthropic API (see [Models, cost, privacy](#models-cost-privacy)).

### Mac and iPhone (for `doctor` and `scripts/phone.py`)

**Why a real iPhone and not the Xcode Simulator:**

- The Simulator only runs apps built from source. Taxfix is an App Store binary, iPhone-only, with no Mac build.
- iPhone Mirroring would let a Mac control the phone, but Apple has it switched off in the EU.
- **XCUITest** (Apple's UI-testing framework) can attach to *any* installed app by bundle id. Appium's XCUITest driver builds a small test runner (WebDriverAgent) with Xcode, installs it on your phone and exposes the app's accessibility tree. `phone.py` sees real buttons and fields, not just pixels, so it acts by element and gets reliable taps and readable field values.

**Steps:**

1. **iPhone:** connect by USB, tap *Trust*, enable *Settings → Privacy & Security → Developer Mode* (the phone restarts). While working, set Auto-Lock to *Never* and keep the phone plugged in.
2. **Tools:** `scripts/setup_mac.sh`. It checks Xcode, installs Appium and the XCUITest driver, creates `.venv`, runs the tests, lists your device UDID and writes `config.yaml`.
   *On an iOS beta? You need the matching Xcode beta.*
3. **Signing WebDriverAgent:** in Xcode → Settings → Accounts, add your Apple ID (a free Personal Team works, but its profiles expire after 7 days, so you rebuild by re-running `doctor`). Put your Team ID in `device.xcode_org_id` and a unique `device.wda_bundle_id` (e.g. `com.<you>.WebDriverAgentRunner`).
   If automatic signing fails, run `appium driver run xcuitest open-wda`, select your team for *WebDriverAgentRunner*, set the same bundle id, and run *Product → Test* once on the phone. Then trust the developer on the phone: *Settings → General → VPN & Device Management*.
4. **Bundle id:** `scripts/find_bundle_id.sh <UDID>`. The default `de.taxfix.Taxfix` comes from a third-party listing, so confirm it here.
5. **Check:** start `appium` in one terminal, then run `python -m steuerkit doctor` in another. It checks the Appium/WebDriverAgent connection and prints Taxfix's current screen as a numbered element list, and saves a screenshot under `work/`.

## `advise`: across all your years

```bash
python -m steuerkit advise          # intake → analysis → your answers → re-analysis → work/advice.md
python -m steuerkit advise --no-questions   # analyse only; questions are listed in advice.md
```

1. **Intake (once).** It asks for the facts that decide everything: when you registered in Germany, your first degree and whether it was completed, any German study period, jobs (Werkstudent, full-time, abroad), which years already have a return or a Bescheid, and yes/no flags (foreign accounts, support for relatives, scholarship, blocked account, study loan, job move). These are saved to `work/profile.json`, or you can put them in `config.yaml → profile:`.
2. **Code computes the dates.** For each year: residency (full, partial, none), whether you were studying, the voluntary-return deadline (4 years) and the loss-determination window (7 years if no Bescheid exists). Deadlines within 60 days are flagged **URGENT**. The model is told not to recompute any of this.
3. **Code reads every bank statement of every year** (`steuerkit/advise/signals.py`). Regex detectors catch blocked-account payouts, transfers abroad, university fees, visa offices, language courses, flights, moving costs, insurance, salary months per employer, job-search costs, certifications, phone/internet, donations, foreign brokers, benefits and tax-office refunds. Checks find employer-reimbursed expenses and costs booked in the wrong year. Blocked-account payouts and family transfers are treated as not income.
4. **The LLM analyses** the profile, the computed year table, the signals, money flows per counterparty and your existing ledgers against a **sourced rulebook** (`steuerkit/advise/knowledge.py`). Each finding traces cause → mechanism → effect, cites evidence (`2024/D004`, `s1:r57`) and a rule. The output has four parts:
   - **Savings:** e.g. costs of a second degree → loss carryforward → offsets later salary years; student-job wage-tax refunds; support for relatives abroad; job move; job search.
   - **Must declare:** foreign capital income, foreign income before arrival, benefits.
   - **Challenged items:** language courses, deposits, reimbursed or scholarship-funded costs, wrong-year bookings.
   - **Questions:** up to 12, most valuable first. Answer each in one line (`?` shows why it's asked).
5. **Your answers go where they belong.** Amounts for one year become *confirmed* facts in that year's ledger. Situation answers update the profile. Then it re-analyses.

`work/advice.md` gives a year-by-year plan (file / file to record the loss / not needed / too late, each with its deadline), the findings, the rules used with their legal basis and source, and the commands for each year to file. Re-run `advise` any time; answered questions are not asked again.

**What the rulebook covers** (each rule marked *settled* or *arguable*):

| Area | Rules |
|---|---|
| Study | second degree as deductible costs and loss carryforward, university as workplace, study-loan interest, 7-year loss window, effect of an existing Bescheid |
| Arriving | foreign income before arrival raises the rate, limits on costs paid before moving, blocked account, gifts and own transfers |
| Working | Werkstudent refunds, mid-year first job, job move, job search, degree recognition, work expenses, Taxfix fee, self-paid medical costs |
| Abroad | foreign capital income and treaty credit, support for relatives abroad |
| Guards | language courses, payment-year rule (§11 EStG), reimbursements and scholarships, insurance doesn't carry forward in loss years |

Country-specific details (home-country banks and remittance channels, the country group for support payments, withholding tax) come from [country presets](#country-presets), not from the rulebook.

## Each tax year

```bash
source .venv/bin/activate
python -m steuerkit --year 2024 ingest      # documents + statements → work/2024/ledger.json
python -m steuerkit --year 2024 review      # confirm / reject / edit, answer open questions
python -m steuerkit --year 2024 review --plan work/2024/precheck.md   # apply a written review plan first
```

Then, following [PLAYBOOK.md](PLAYBOOK.md):

1. Write the entry sheet `work/2024/taxfix-entry.md` from `templates/taxfix-entry.md`.
2. Enter it in Taxfix by hand, or with `scripts/phone.py` (below).
3. Read every value back, run review 1 and review 2.
4. You submit and pay in Taxfix.

Details:

- **Order.** Ingest knows your profile for that year (second degree, blocked account, support payments …) and files study costs under *Studienkosten* instead of ignoring them. Process the earliest study year first, so the Finanzamt can determine the loss and carry it into later years (Taxfix does not know other years' losses; its refund estimate for a later year ignores them and the Finanzamt applies the loss afterwards). Taxfix offers only recent years; for an older year that is only open for a loss determination, `advice.md` says so, and that year goes through ELSTER instead.
- **Layout:** one folder per tax year, `input/2024/documents` and `input/2024/statements`, and so on. `paths.documents` and `paths.statements` in `config.yaml` take a `{year}` placeholder, filled from `tax_year` or `--year`. `advise` reads the statements of every year folder.
- **input/<year>/documents:** Lohnsteuerbescheinigung(en), invoices for work equipment / courses / certifications / books, Spendenbescheinigungen, Nebenkostenabrechnung (§35a lines), insurance certificates, Jahressteuerbescheinigung from your broker, Leistungsbescheide. PDF, JPG/PNG/HEIC (HEIC is converted with macOS's built-in `sips`; elsewhere convert it to JPEG first), TXT or EML (saved e-mails: headers and body are read, attachments are only listed by name, so save them as separate files). Byte-identical duplicates are skipped so nothing is counted twice.
- **input/<year>/statements:** bank exports as CSV (ING, DKB, Sparkasse, N26 … recognised automatically), XLSX or PDF. Only bookings in the tax year are classified. A booking that matches a receipt (same amount, ±21 days) is merged into the receipt.
- **config.yaml → user_facts:** facts no document holds, such as commute distance, office days, home-office days, how you commute, marital status; add `year: <tax year>` to a fact to apply it to that year only (default: every year).
- **Review plan:** `review --plan work/<year>/precheck.md` reads a markdown guide whose table rows are `| id | label | value | do | reason |` (`do` = confirm / reject / `edit → value` / skip / merged / —; a later row for the same id wins) and applies them in one go. A row is applied only if its id exists, the fact is still proposed, and its value equals the ledger's (±0.01; text compared loosely). Mismatches, unknown ids, edits (old → new) and facts without a row are listed, then you answer one question, `Apply these N decisions? [y/N]` (default No). Your own facts are never touched, and questions are not auto-answered. The normal interactive review follows for whatever is still proposed and for the open questions. `--threshold` sets the confidence for bulk-confirming document facts.
- **Question answers:** open questions are consolidated at ingest (one model call drops duplicates and anything the profile, your facts or earlier answers already settle). Answers you give live in the ledger as `answered_questions`, and you can pre-answer questions in `work/<year>/question-answers.yaml`, a list of `{q: <question text>, status: answered|skip, a: <text>}`. `review` resolves every matching open question from it (exact text, else ignoring case/whitespace and the `<file>: ` prefix), prints `N questions resolved from question-answers.yaml`, and asks near-duplicate questions once.
- Re-running `ingest` keeps every review decision. It only adds what's new. `--fresh` starts over.

## Driving the phone: `scripts/phone.py`

`scripts/phone.py` is the only way this toolkit touches the phone. It runs **one command or one batch at a time**, so you (or an assistant you supervise) look at the screen between steps:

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
python scripts/phone.py hidekb
python scripts/phone.py alert accept|dismiss [label]   # on a payment/submit alert only: alert dismiss Abbrechen
python scripts/phone.py do "tap 3; type 5 663,30; tapt Weiter; screen"   # batch
python scripts/phone.py close                    # end the Appium session
```

- `-c/--config PATH` selects the config file (default: `config.yaml` in the current directory). State (last screen, Appium session, screenshots) is kept in `<work>/phone/`.
- Every tap, typing, blind tap, drag and alert passes the [guardrails](#guardrails); `scroll`, `back` and `hidekb` do not. The runner re-reads the live screen before each acting step. A refusal or a driver error stops the batch; you then do that step yourself on the phone. List the screen (`screen`) before using ids from it.
- Device layer: `steuerkit/adapters/taxfix/device/base.py` defines a `Driver` protocol. `IOSAppiumDriver` drives the real iPhone through Appium XCUITest/WebDriverAgent; `FixtureDriver` replays synthetic screens offline (demo and tests). Another driver, for example Playwright against a web version, could implement the same protocol.

## Country presets

`profile.home_country` selects a preset in `steuerkit/countries.py`. A preset adds home-country patterns to the statement detectors (banks and remittance channels, airlines and travel portals, investment platforms, education lenders, admission-check payees) and a few checked facts to the analysis (for example the BMF country group for support payments and the name of the local withholding tax). Detecting a statement file's currency from the bank and its header spellings (Rs) use all presets, because that is a property of the file, not of the person.

- One preset ships today: **India**.
- Without a matching preset, only the generic detectors are used; everything else works the same.
- New presets are welcome as contributions, with sources (see [Contributing](#contributing)).

## Files

| Path | What |
|---|---|
| `steuerkit/cli.py` | commands: `init`, `advise`, `ingest`, `review`, `doctor`, `demo` |
| `steuerkit/config.py` | config model and default guardrail terms |
| `steuerkit/advise/` | profile and intake, per-year deadlines (`profile.py`), statement detectors and checks (`signals.py`), sourced rulebook (`knowledge.py`), analysis and Q&A loop |
| `steuerkit/ingest/` | document extraction (cited facts), bank-statement parsing and classification, merge with the previous ledger |
| `steuerkit/review.py`, `steuerkit/plan.py` | interactive review, review plans, `work/<year>/review.md` |
| `steuerkit/questions.py` | question-answers file, grouping, consolidation |
| `steuerkit/llm.py` | model backends: `claude` CLI or Anthropic API |
| `steuerkit/adapters/taxfix/guardrails.py` | stop terms, sensitive fields and values: the checks every phone action passes |
| `steuerkit/adapters/taxfix/phone.py` | the phone command runner behind `scripts/phone.py` (commands, batches, session reuse) |
| `steuerkit/adapters/taxfix/device/` | `base.py` (`Driver` protocol), `ios_appium.py` (real iPhone via Appium), `fixture.py` (offline driver), `screen.py` (page source → numbered element list) |
| `steuerkit/countries.py` | country presets |
| `steuerkit/demo/` | the offline demo and its synthetic fixtures |
| `scripts/phone.py` | command-line entry point for driving Taxfix |
| `scripts/setup_mac.sh`, `scripts/find_bundle_id.sh` | one-time Mac setup, Taxfix bundle id |
| `PLAYBOOK.md`, `templates/` | the full procedure (staging, question pass, review plan, audit, entry sheet, phone entry, two reviews, after submission) and templates for its main files |
| `tests/` | unit and integration tests, all offline |

## Models, cost, privacy

- `extract_model` (default `claude-opus-5-5`) reads documents and classifies bookings. Results are cached by file hash, so re-runs are free.
- `advise_model` (default `claude-opus-5-5`) runs the cross-year analysis in `advise`.
- `max_parallel` (default 4) is how many model calls `ingest` runs at once (documents, statement files, classification batches). Results are merged in file order, so the ledger doesn't depend on timing. Set it to 1 to go one call at a time, or lower it if you hit rate limits.
- **No API key needed by default.** `llm.backend: claude_code` runs every call through the `claude` CLI you are logged in to (`claude -p`, with tools, MCP servers, plugins and settings switched off, and the answer forced into a JSON schema), so usage counts against that account. Set `llm.backend: api` to call the Anthropic API with `ANTHROPIC_API_KEY` instead.
- `phone.py` and `doctor` make no model calls. The demo makes none either.
- **Privacy:** your documents and statement lines are sent to the model provider (Anthropic) by either backend. Phone screenshots are sent only if an assistant takes them with `phone.py shot` / `screen --shot` and reads them. `input/` and `work/` are gitignored; `work/phone/` can hold screenshots of your tax data, so treat it like the documents.

## Limits

- The phone runner has been used on real returns, but Taxfix changes its screens. Expect to adjust: read every screen, and update the entry sheet and the stop terms when the app changes.
- A stop term can match a harmless control (e.g. a crypto row labelled *Purchase and sale*, or *Eingabe löschen*). That is intended: the step is refused and you do it by hand.
- The reverse also holds: stop terms match labels, and an app update can rename a button. *Zur Abgabe vorbereiten* / *Prepare for submission* and *Weiter zur Abgabe* are refused today; a new wording might not be. Stopping at the result screen stays part of the procedure. Add new labels to `guardrails.extra_stop_terms` when you see them.
- No uploads of receipts into Taxfix and no ELSTER data retrieval. Values are entered field by field.
- The rulebook was last checked against its cited sources in November 2026. *Arguable* items (blocked-account and visa fees, degree recognition, costs paid before moving) have no clear ruling. For a large loss carryforward, support payments abroad, or a year that already has a Bescheid, one appointment with a Lohnsteuerhilfeverein or Steuerberater is worth it.
- Taxfix also runs in a browser with synced data. A Playwright driver implementing `steuerkit/adapters/taxfix/device/base.py` would be a smaller, faster alternative to the iPhone; nothing else would need to change.

## Contributing

- **Country presets** (`steuerkit/countries.py`): append a `CountryPreset` with home-country banks, remittance channels, airlines, platforms, university/admission payees (`university_patterns`), currency and currency spellings in statement headers (`currency_aliases`; an alias claimed by two presets is treated as unknown). Facts the analysis presents as facts (country group, withholding tax, notes) need a source: the BMF Ländergruppeneinteilung, the double-tax treaty.
- **Rulebook** changes (`steuerkit/advise/knowledge.py`): cite the law, ruling or official guidance, and mark the rule *settled* or *arguable*.
- Run the tests before a pull request: `pip install -e '.[dev]' && pytest`. They run offline.
- Because the project is licensed for noncommercial use and the licensor also grants commercial licenses, contributions are accepted only if you agree that the licensor may distribute them under both. Say so in the pull request.
- Never put real documents, statements, identifiers or screenshots in issues, fixtures or tests; use synthetic data like `steuerkit/demo/fixtures/`.

## License and commercial use

This project is **source-available, not open source**: it is licensed under the
[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)
(SPDX `PolyForm-Noncommercial-1.0.0`), full text in [LICENSE](LICENSE). It is not an OSI-approved license.

In plain words (the LICENSE text is what counts):

- **Free for noncommercial use.** Anyone may use, copy, change and share it for a noncommercial purpose, for example to prepare your own or your household's tax return, to study it, or in a charity, school, public research body or government institution.
- **Commercial use needs a commercial license.** That covers, for example, offering it as a hosted service (SaaS), selling it or a product built on it, using it in a tax-preparation, bookkeeping or advisory business, or any other use for a business purpose. Ask for written permission or a commercial license: Kunal Gehlot <Kunal.gehlot@rwth-aachen.de>.
- Keep the `Required Notice:` lines from LICENSE in every copy you pass on.

Dependencies (checked for the macOS wheels current in December 2026): the Python packages are under permissive licenses (MIT, BSD, Apache-2.0, PSF, MIT-CMU) or MPL-2.0 (`certifi`); the native libraries bundled in the Pillow and cryptography wheels are permissive or public domain (FreeType is used under its FreeType License option). HEIC photos are converted with the operating system's tool rather than a GPL-licensed plugin. If you add a dependency, check its bundled libraries too, not only its package metadata.
