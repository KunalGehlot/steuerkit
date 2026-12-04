# Input manifest, tax year <year>

Copy this file to `input/<year>/MANIFEST.md` and fill it in. One manifest per tax year.

How the files got here: copied with `cp -p` (or extracted with a PDF tool, original untouched) from the documents folder. Source paths are relative to the documents folder (written `<documents>/…`). Nothing is moved, renamed in place or edited.

**Mask order, customer, account, card, policy and tax numbers** in staged file names and in the source-path column (write `<order>` or keep only the last 2 digits). Never copy an ID or IBAN into this file.

Rows marked EXAMPLE are placeholders. Delete them.

## Documents

| Staged file | Source path (+ pages) | Why relevant / expected field |
|---|---|---|
| EXAMPLE - delete: employer_LStB-<year>.pdf | <documents>/<employer>/Lohnsteuerbescheinigung <year>.pdf p1 | Electronic wage-tax certificate, period 01.01.-31.12., lines 3, 4, 5, 6, 22a, 23a, 28 |
| EXAMPLE - delete: university_Immatrikulationsbescheinigung-<term>.pdf | <documents>/<university>/<term>.pdf | Proof of full-time enrolment (second degree, work-related expense) |
| EXAMPLE - delete: shop_Rechnung_<order>_Schreibtischstuhl.pdf | <documents>/<shop>/<year>/... | Work item, paid from the owner's own account on <date> |

## Statements

| Staged file | Source path | Account / period | Notes |
|---|---|---|---|
| EXAMPLE - delete: bank-giro_<year>-01-01_to_<year>-12-31.csv | <documents>/<bank>/<year>/export.csv | Current account, full year | CSV export checked against the PDF statements |
| EXAMPLE - delete: card_<year>.pdf | <documents>/<card issuer>/<year>/ | Credit card, 12 statements | No bookings in this year |

## Certificates retrieved from the tax office (ELSTER Belegabruf)

| Staged file | What it holds | Retrieved on |
|---|---|---|
| EXAMPLE - delete: the certificate PDFs; keep any markdown transcript (elster_<year>_Belege.md) outside `input/<year>/documents/`, e.g. in `work/<year>/`, or stage only one of PDF and transcript, else ingest extracts the certificate twice | Lohnsteuerbescheinigung(en), health-insurance and pension certificates as transcribed | <date> |

## Left out on purpose (and why)

| File or item | Reason |
|---|---|
| EXAMPLE - delete: invoice for a gift | Bought for another person (payer rule: not the owner's cost) |
| EXAMPLE - delete: second copy of an invoice | Byte-identical duplicate of a staged file |
| EXAMPLE - delete: mixed private/work subscription | Arguable, no accepted split rule; left out (disputed-cost rule). Add later if the owner asks |
| EXAMPLE - delete: refunded order | Refunded by the shop, nothing paid |

## Password-protected or unreadable files (not staged)

| File | Source path | What it would contain | Action |
|---|---|---|---|
| EXAMPLE - delete: tax certificate of a foreign bank | <documents>/<bank>/<file>.pdf | Interest certificate | Owner supplies the password or a screenshot; unlocked copy goes beside the original, original untouched |

## Still missing (to obtain)

See `documents-to-obtain.md`. List only what is still open for this year.

| Document | From where | Needed for |
|---|---|---|
| EXAMPLE - delete: bank tax certificate | Online banking | Capital-income lines; proof of tax withheld |

## Notes

- Which statement files are missing for which account and month (gaps are found by balances: the closing balance of one statement must equal the opening balance of the next).
- Anything staged twice in different batches and which copy counts.
- Date of each later batch: add a section "Staged <date> (batch 2: ...)" instead of rewriting rows.
