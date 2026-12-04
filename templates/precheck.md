# <year> review guide (keep open next to `python -m steuerkit --year <year> review`)

Copy to `work/<year>/precheck.md`. Written by you or your assistant from the ledger, the documents and the statements, then corrected by the audit (`audit.md`). Mark every audit change "audit <date>". Personal IDs are masked here. Not tax advice.

Rows and examples below are fictitious placeholders (Max Mustermann, Muster GmbH). Delete them and write the real ones.

## <year> in five lines

1. **Result.** Wage <amount> against work-related expenses <amount> gives income of <amount> (loss or profit). Expected tax: <amount>. Expected refund: <amount> and where it comes from (wage tax withheld, capital-income tax, ...).
2. **Deductions by block.** Study fees <amount>; study materials <amount>; job (home-office days x flat rate, phone/internet share, work items, applications) <amount>; commute <amount> (or "none: semester ticket already in the contribution").
3. **Loss from earlier years.** Loss of the previous year as entered (provisional until its notice): <amount>. Loss <year>: <amount>. Carry-forward at year end: <amount>. It is used first against the next year's income.
4. **Filing duty.** Mandatory or voluntary, which rule (§46 Abs. 2 Nr. ... EStG, §56 EStDV), deadline. See "Filing duty" below.
5. **Open.** Only what blocks the review. Non-blocking items are listed under "Still open".

## How to run the review

- At the bulk prompt (`Confirm all ... as shown? [y/N]`) answer **N** (default). Many listed facts are rejected (duplicates, other-year payments, line items, metadata), so go one by one.
- `y` confirm, `n` reject, `e` edit value, `s` skip, `q` save and quit. Facts marked *merged* are not shown. Edits change only the value.
- Or apply the whole table at once: `python -m steuerkit --year <year> review --plan work/<year>/precheck.md`. A row is applied only if its id exists, the fact is still proposed and the value matches the ledger (+-0.01, text compared loosely). Mismatches, unknown ids, edits and facts without a row are listed, then you answer `Apply these N decisions? [y/N]`. A later row for the same id wins. Questions are never auto-answered.
- Questions come last. A blank answer skips.
- Where this guide and an earlier draft disagree, this guide follows `answers.md` and the owner's standing decisions.

## 1. Facts, in ledger order

Table format (the parser needs at least the first four cells (id, label, value, do); write the fifth, the reason, as well; the id must look like `D001`, `S012` or `U001`):

- `do` is one of `confirm`, `reject`, `edit → <new value>`, `skip`, `merged`, or `—` (nothing).
- Use `\|` for a pipe inside a cell.
- Numbers: German (`1.234,56`, `663,30`) or English (`1,234.56`, `1234.56`) format, optional minus and a short unit such as `EUR`.
- Reason: one short line. Say who paid, which document, which rule. "arguable" = no clear ruling: claim only if the owner wants it, keep the proof.

| id | label | value | do | reason |
|---|---|---|---|---|
| D001 | EXAMPLE: Desk chair (shop invoice, <date>) | <amount> EUR | confirm | work equipment, paid by the owner's card on <date> |
| D002 | EXAMPLE: Payment line of the same invoice | <amount> EUR | reject | same payment as D001 |
| D003 | EXAMPLE: Name | Max Mustermann | confirm | correct name |
| D004 | EXAMPLE: Address line (c/o variant) | Musterstrasse 1, 12345 Musterstadt | reject | duplicate of the address fact |
| D005 | EXAMPLE: Gift for another person | <amount> EUR | reject | not the owner's cost (payer rule) |
| D006 | EXAMPLE: Laptop repair | <amount> EUR | edit → <amount> | owner bore only part, the rest was refunded (net cost); 50 % mixed use |
| D007 | EXAMPLE: Streaming subscription | <amount> EUR | reject | private |
| D008 | EXAMPLE: Semester contribution | <amount> EUR | confirm | second degree; includes the semester ticket, so no distance allowance |
| S001 | EXAMPLE: Bank booking with no document | <amount> EUR | skip | purpose unknown, asked in question 4 |
| U001 | EXAMPLE: Marital status (owner fact) | single | — | user facts are never touched |

Counts after the audit: confirm <n>, reject <n>, edit <n>, skip <n>, merged <n> (total <n>).

### Facts added later (batch 2, <date>)

Same table, one block per ingest.

### Totals after this guide (confirmed + edited + user facts, EUR)

| Block | EUR |
|---|---|
| Fees and contributions | <amount> |
| Study materials | <amount> |
| Job: home office, phone/internet, work items, applications | <amount> |
| Work-related expenses | <amount> |
| Wage (certificate line 3) | <amount> |
| **Income from employment** | <amount> |

## 2. Open questions

One row per question, in ledger order. `type` rows carry the exact text to type. `skip` rows say why nothing is needed. Questions are answered interactively, or pre-answered in `work/<year>/question-answers.yaml` (same text, same answer).

| # | topic | verdict |
|---|---|---|
| 0 | EXAMPLE: chair, work or study share | type `Used only for work and study; claim 100 %` |
| 1 | EXAMPLE: chair, payment date | skip, no effect (ordered in the year) |
| 2 | EXAMPLE: headphones, use | type `Private; not claimed` |

## Still open (only the owner can say)

At most five. Each with the money effect and the default if unanswered.

## Filing duty <year>

- Mandatory? Which numbered case of §46 Abs. 2 EStG applies or not; the wage-tax-deduction test; the foreign-income test; the loss-determination rule (§56 S. 2 EStDV).
- Deadline (regular, extended, voluntary four-year).
- Late-filing surcharge: automatic (excluded at 0 tax, §152 Abs. 3 Nr. 2 AO) and discretionary.
- Recommendation: file together with / right after the previous year.

## Things to watch

- Items that need receipts kept.
- Items where the payment year differs from the document year.
- Items where another person's account or card paid.
- Whole-euro fields in your frontend (Taxfix has several) and what they cost in rounding.

## Audit changes

| Date | What changed | Why | Effect on the result |
|---|---|---|---|
| <date> | EXAMPLE: commute removed | semester ticket already claimed (§9 Abs. 2 EStG) | -<amount> |
