# Taxfix <year> run log (<date>)

Part of the optional Taxfix adapter (see PLAYBOOK.md, "Taxfix adapter").

Copy to `work/<year>/taxfix-run.md`. One bullet per screen or topic, written by whoever enters the data (you or your assistant) while working. Source of truth for what to enter: `work/<year>/taxfix-entry.md`. No identifiers, no IBAN, no account numbers. Device: <iPhone / iPad>. Rows marked EXAMPLE are placeholders; delete them.

Start: <where the app was: Taxes tab, "<year> - Continue" or "Start", overview, progress %>.

## Screens (in the order done)

Format: `- <topic>: '<question>' -> <answer>. <carried over? changed?> <field format note>`

- EXAMPLE - delete: About you: 'Did any of this apply in <year>?' -> None (carried over: Move was ticked, unticked).
- EXAMPLE - delete: Job > Annual payslip: class 1; period <dd.mm.-dd.mm.>; Z3 <amount>; Z22a <amount>; Z23a <amount>; Z28 <amount>; all else 0. Taxfix flagged 22a/23a "unusual", kept as printed.
- EXAMPLE - delete: Education > Miscellaneous 1: 'Fachbuch Thesis' <whole euros> (exact <amount>; field is whole euros only, truncated).
- EXAMPLE - delete: Personal details: Steuer-ID prefilled, confirmed, not typed, not logged.

## Carried-over answers changed

| Screen | Carried value | Entered |
|---|---|---|
| EXAMPLE - delete: Education > Cost types | Drives and absences | None of these costs |

## Refusals, crashes, handoffs

For each: time, screen, what happened, state left on the device, what the owner must do. Do not work around a guard.

- HANDOFF <n> (<time>): <state, what is left, what the owner does next>.

## RESULT screen

- Expected result: <amount> refund / tax. "You are legally required to file" label: <yes/no>.
- Breakdown: gross wage <amount>; work-related expenses <amount> = <block> + <block> + ...; work income <amount>; total income <amount>; pension <amount>; health and care <amount>; taxable income <amount>; tax <amount>; withheld <amount>; refund <amount>.
- Versus the entry sheet: each difference with its cause (Taxfix rounds each line up / profit down / whole-euro field / loss not known).

## FINAL STATUS (<date and time>)

- All <n> categories complete. Device left on the result screen. "Prepare for submission" NOT tapped. Nothing submitted, paid, accepted or subscribed. No identifier typed. No ELSTER import, bank linking or upload.
- Carried-over answers changed: see the table above.
- Not representable in Taxfix: <list> (goes into the Finanzamt note).

## REVIEW 1 (<date>)

Every section summary opened and compared with `taxfix-entry.md`, `audit.md` and the certificates. Read-only: no field changed, nothing confirmed, nothing submitted. Identifiers not read out or logged.

- About you: <values> - OK
- Job topics <n>/<n> (<list>) - OK
- Payslip data 1..n: <class, period, non-zero lines> - OK
- Health insurance: <values> - OK
- Work from home / phone and internet / applications / work items - OK
- Income topics: <values> - OK
- Education: <values> - OK
- Expenses: <values> - OK
- Personal details: name, birth date, Steuer-ID present, address, tax office, Steuernummer, IBAN present, loss offset - OK
- Result breakdown: each line vs. the sheet - OK (rounding explained)
- Rows that could not be opened (blocked by the guard): <list>
- Mismatches found: <none / list>. Fixes: <none / list>.
- Device left on: <screen>.

## REVIEW 2 (<date>)

Independent compliance check, see `work/<year>/review2.md`. Verdict: <submit as is / after answers>. Questions answered by the owner: <summary>. Fixes applied: <none / list, each followed by a short REVIEW 1 block for the changed sections>.

## <CHANGE> ADDED (<date>)  (repeat for every later change, for example "FREELANCE ADDED")

- What changed, path in the app, new values, new result, what else was verified unchanged.

## FILED (<date>)

The owner submitted the <year> return via Taxfix on <date>. Taxfix mails: received / sent to <Finanzamt> on <date> / payment notice. Mails saved to <folder> and indexed. Next: note or letter to the Finanzamt, receipt bundle, final check against the transmitted printout.
