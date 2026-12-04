# Taxfix entry sheet, tax year <year> (audit <date>)

Part of the optional Taxfix adapter; for Mein ELSTER or other software use the package from `python -m steuerkit package` instead. `python -m steuerkit package work/<year>/return.yaml --target taxfix` writes a draft of this sheet to `work/<year>/package/taxfix/entry-sheet.md`.

Copy to `work/<year>/taxfix-entry.md`. This is the **source of truth** for whoever enters the return in Taxfix (you by hand, or your assistant through `scripts/phone.py`). It follows the order of the Taxfix screens (About you, Job, Income, Self-employed if any, Education, Expenses, Personal details). Amounts are in German format (comma for decimals). Placeholders like `<amount>` and `<date>` are filled from `audit.md`. Delete rows that do not apply.

## Field rules (apply on every screen)

- **Free text: at most 30 characters.** A very long text crashed the app. Screenshot after every free-text field. Prefer plain ASCII if an umlaut misbehaves.
- **Whole-euro fields drop decimals** (they do not round): education "miscellaneous", business-trip transport and hotel, foreign income gross, and some others. Type the whole euro, rounded **down**. The sheet gives the exact value and the whole-euro value.
- **Fields with cents:** payslip lines, tuition/fees lines, phone/internet total, "other work costs", self-employed receipts and expenses, capital-income lines.
- Foreign address form: street at most 25 characters, house number must start with a digit.
- After each typed value: `phone.py screen` and read it back. Retype if it did not stick.
- Never tap "Prepare for submission", plan, pay or subscribe. Stop at the result screen.

## Before confirming each screen: untick the carried-over answers

Taxfix reuses the answers of the previous year. Untick or change anything this sheet does not list, especially:

- About you: Move, Residency outside Germany, Income from outside Germany (unless they apply this year).
- About you: Main activities (add or remove "Freelance").
- Job: last year's work items, application costs and payslip. Overwrite or delete.
- Education: "Drives and absences" with last year's days, km and period. Select "None of these costs" when no trip is claimed.
- Education: fee and miscellaneous items. Overwrite text **and** amount. Items cannot be deleted; set an unusable item to 0 and the text to "not documented".
- Amounts suggested by Taxfix (for example the sickness-benefit share) and amounts carried silently (long-term care). Check them in the section summary.
- Income: capital gains / crypto topics ticked last year.
- Personal details: Steuernummer answer, tax office, address.

Whenever the sheet differs from the carried value, log it in `taxfix-run.md` under "Carried-over answers changed".

## Identifiers the owner types themself (not written here)

- **Steuer-ID:** on the wage-tax certificate or the ELSTER Belegabruf header. Typed by the owner in the first year, prefilled later (only confirm).
- **IBAN for the refund:** the owner's own account. Typed by the owner, prefilled later.
- **Steuernummer:** "No" for a first return; after the first assessment it exists. Ask the owner before each later submission.
- Taxfix login, Face ID, any ELSTER or Apple confirmation.

## Expected result

| Item | Expected (exact) | Taxfix will show (rounded) |
|---|---|---|
| Work-related expenses | <amount> | <amount> |
| Income from employment (loss if negative) | <amount> | <amount> |
| Tax | <amount> | <amount> |
| Refund | <amount> | <amount> |
| Refund after the Finanzamt applies earlier losses | <amount> | not shown |

Differences to expect: Taxfix rounds each deduction line up, profit and gross wage down, and shows withheld tax rounded up. Whole-euro fields cost a few euros. Taxfix does not know losses of other years. The "legally required to file" label is generic.

## 1. About you

| Screen | Answer | Carried over: change? |
|---|---|---|
| Tax year | <year> | |
| Did any of this apply in <year>? (move, residency outside Germany, income from outside Germany) | <None / Move / ...> | untick everything not listed |
| Main reason for moving (if Move) | Personal reasons / ... (list has no "studies") | |
| Married / partnership | <No> | |
| Main activities in Germany | <Employed / Studied / Freelance> | add or remove Freelance |
| Freelance follow-ups (small-business rule, special circumstances, specific conditions) | <Yes / No> each | read each prefilled answer |
| Other income (pension, renting, PV, agriculture) | <No> ("Renting" = own property only) | |
| Children | <No> | |

## 2. Job

### 2.1 Overview screens

| Screen | Answer | Carried over: change? |
|---|---|---|
| Job group | <Office work> | |
| Commute / trips / absences for work? | <Yes / No> | |
| Which of these for work? | <Home office, Phone/internet, Applied for jobs, Work items> (not Training when the degree goes under Education) | |
| Work-equipment costs? | <Yes: items below / No> | |
| Apply the flat rate for work items instead? | <No: actual items are higher> | |
| Other costs (tax advisor, union, second household) | <No> | |
| Further work costs (bank fees, legal, loan interest) | <No> | |

### 2.2 Annual payslips (one entry per certificate; "Enter manually")

| Line | Certificate 1 (<employer>) | Certificate 2 (<employer>, if any) |
|---|---|---|
| Tax class | <class> | <class> |
| Period | <dd.mm.-dd.mm.> | <dd.mm.-dd.mm.> |
| Z3 gross | <amount> | <amount> |
| Z4 wage tax | <amount> | <amount> |
| Z5 solidarity / Z6 church tax | <amount> / <amount> | <amount> / <amount> |
| Z22a employer pension share | <amount> | <amount> |
| Z23a employee pension share | <amount> | <amount> |
| Z25 / Z26 / Z27 (health / care / unemployment, employee) | <amount> | <amount> |
| **Z28** private health/care **or minimum value** | <amount> | <amount> |
| all other lines | 0 | 0 |

Add a column per further certificate. A tax class VI certificate (a second job, or a one-off payment after leaving a job) is its own entry with class 6.

- Z28 is the employer's minimum value, not a payment. Never in Z26. Never counted again as insurance.
- "Unusual" flag for Z22a > Z23a: keep the printed values.
- "Another annual payslip?" Yes after all but the last. Periods must not overlap. Exactly <n> payslips at the end.

### 2.3 Health insurance (own payments, from the insurer's certificate)

| Screen | Answer | Carried over: change? |
|---|---|---|
| Paid own contributions? | <Yes> | |
| Type | <Public / Private> | |
| Reimbursed by the insurer / bonus? | <No> | |
| Student health-insurance scheme? | <Yes / No> | |
| Total self-paid health insurance | <amount> | overwrite |
| Share with sickness-benefit entitlement | <amount> (0 if the certificate says "without entitlement") | overwrite Taxfix's suggestion |
| Long-term care | <amount> | overwrite; Taxfix may take last year's value without asking |
| Reimbursement amount | <0> | |
| Supplementary insurance | <No> | |

### 2.4 Commute and business trips (if any)

| Field | Value |
|---|---|
| Workplace | <employer>, <street, ZIP, city> (search result) |
| Home | <street, ZIP, city> of the period |
| Distance | **shortest road route** <km> (not Taxfix's default) |
| Period / days | <dd.mm.-dd.mm.> / <n> days (enter the total yourself) |
| Transport and cost | <public transport / car>; <amount> |
| Business trips | per trip: type, destination, dates, overnight, meals provided, transport (whole euros), hotel (whole euros), reimbursements No |

### 2.5 Work from home

| Screen | Answer | Carried over: change? |
|---|---|---|
| Days worked only from home | <n> | overwrite |
| Actual room costs instead of the flat rate? | <No> | |

### 2.6 Phone and internet

| Screen | Answer | Carried over: change? |
|---|---|---|
| Amount spent in <year> (owner's own share only) | <amount> | overwrite |
| Claim 20 %? | <Yes> (Taxfix: <amount>) | |

### 2.7 Work items

| Description (at most 30 characters) | Bought | Price | Work share |
|---|---|---|---|
| `<EXAMPLE: Schreibtischstuhl>` | <date> | <amount> | <100 %> |

### 2.8 Applications

| Screen | Answer |
|---|---|
| Type / number | <Online applications / 0> |
| Other cost 1 (at most 30) | `<EXAMPLE: Jobportal Premium>` <amount> |

### 2.9 Other work costs

| Description (at most 30) | Amount |
|---|---|
| `<EXAMPLE: Fahrt Behoerde>` | <amount> |

## 3. Income

| Screen | Answer | Carried over: change? |
|---|---|---|
| Wage-replacement benefits received or repaid? | <No> | |
| Income from investments / crypto / private sales? | <Yes: Capital gains + Crypto / No> | untick last year's topics if nothing to enter |
| Other income (maintenance, commission, other) | <No> | |
| Foreign income | <not offered / not ticked> | |

### 3.1 Capital income (one entry per certificate)

"Complete for the lower-tax check (Günstigerprüfung)": <Yes>. Enter as printed on the certificate.

| Field | Certificate 1 | Certificate 2 |
|---|---|---|
| Capital income (Z7) | <amount> | <amount> |
| of which share gains (Z8) | <amount> | <amount> |
| Losses without shares (Z15) | <amount> | <amount> |
| Capital-gains tax | <amount> | <amount> |
| Solidarity surcharge | <amount> | <amount> |
| Church tax | 0 | 0 |
| Foreign tax credited | <amount> | <amount> |
| Allowance used | <amount> | <amount> |

Covered by an exemption order (Freistellungsauftrag) and no tax withheld: nothing to enter.

### 3.2 Crypto / private sales

| Description | Bought | Sold | Sale price | Costs | Purchase price | Gain |
|---|---|---|---|---|---|---|
| `<EXAMPLE: Bitcoin>` | <date> | <date> | <amount> | <amount> | <amount> | <amount> |

### 3.3 Foreign income (only in an arrival or departure year)

| Field | Value |
|---|---|
| Date of move | <date> |
| Types of income while abroad | <wage / other> |
| Gross amounts (whole euros) | <amount> / <amount> |
| Address abroad in that year | <street (at most 25), house number (starts with a digit), ZIP, city, country> |
| Period lived there | <date> to <date> |

## 4. Self-employed (only if "Freelance" is ticked)

| Screen | Answer |
|---|---|
| Description (at most 30) | `<short description of the activity>` |
| Trips, home office, training, phone for the activity | <No> |
| Work equipment / rent / lunches / legal / advertising | <No / None of them> |
| Other expenses to check | <Yes: platform fees> / <No> |
| Income: total amount (cents allowed) | <amount> receipts |
| Expenses | <amount> |
| Start date | <date> |
| Registered business? | <No> |
| Profession | <profession from Taxfix's list> (Taxfix may say it "counts as freelance work": confirm with Ok if right) |
| Small-business rule (§19 UStG) | <Yes / No> |

Profit <amount>. Small side income is covered by the hardship compensation up to the statutory limit; check the figure for the year.

## 5. Education

| Screen | Answer | Carried over: change? |
|---|---|---|
| Type | <Full-time education (university)> | |
| Completed another initial training before? | <Yes / No> (first degree completed <year>) | |
| Cost types (trips / home study / double housekeeping) | <None of these costs> | untick carried "Drives and absences" |
| Other cost types | <Fees and contributions> + <Miscellaneous> | re-tick if unticked |

### Fees and contributions

| # | Description (at most 30) | Amount |
|---|---|---|
| 1 | `<EXAMPLE: Studiengebuehr>` | <amount> |
| 2 | `<EXAMPLE: Semesterbeitrag>` | <amount> |

If Taxfix wants one entry per payment, use one row per payment with the date in the description.

### Miscellaneous (whole euros, rounded down)

| # | Description (at most 30) | Exact | Typed |
|---|---|---|---|
| 1 | `<EXAMPLE: Fachbuch Thesis>` | <amount> | <whole euros> |

Tax-free reimbursement? <No>. Further education? <No>.

## 6. Expenses

| Screen | Answer |
|---|---|
| Insurance, donations, support | <No> (reason: not paid by the owner / already in the payslip / below limit) |
| Church tax, disability, care, survivors | <No> |
| Household services, tradespeople (§35a) | <No> (no Nebenkostenabrechnung with such lines) |
| Extraordinary burdens (medical) | <No> (below the reasonable burden) |
| Other details (prior losses, prepayments) | <No / leave empty> |

## 7. Personal details

| Screen | Answer |
|---|---|
| Name / birth date | <as on the certificates> (confirm) |
| Steuer-ID | the owner types it (first year) / confirm prefilled |
| Current address | <street, ZIP, city>; main residence <Yes> |
| Tax office | the office offered for the current postcode |
| Tax number with this office? | <No> / the number once issued (owner) |
| Account | German account; IBAN typed by the owner / prefilled |
| Loss offset (only if the result is negative) | Set off against next tax year(s) |

## 8. Stop

Stop on the result screen. Write the breakdown into `taxfix-run.md`. "Prepare for submission" leads straight to the plan and payment screens (no preview, no note field). The owner decides there.

## 9. Not entered, on purpose

List every item that was looked at and left out, with the reason (other person's cost, reimbursed, private, arguable, no receipt). This list is what the reviewers read first.

## 10. Note to the Finanzamt (German; the owner confirms every sentence; sent by post or ELSTER after filing, Taxfix has no field)

Skeleton. Write only facts that belong to this year, one short paragraph per point:

> Sehr geehrte Damen und Herren,
>
> meine Einkommensteuererklaerung <year> habe ich am <date> ueber Taxfix elektronisch uebermittelt. Dazu folgende Erlaeuterungen:
>
> 1. <Sachverhalt, zum Beispiel: erste Erklaerung in Deutschland; Grund fuer eine spaete Abgabe.>
> 2. <Sachverhalt, zum Beispiel: Zweitstudium nach abgeschlossenem Erststudium; Zahlungsdaten der Studienkosten.>
> 3. <Sachverhalt, zum Beispiel: Betriebseinnahmen <amount>, Betriebsausgaben <amount>, Gewinn <amount> einer Nebentaetigkeit.>
>
> Mit freundlichen Gruessen
> Max Mustermann

Remove points that do not apply. Never restate a form line. Do not claim completeness. Add name, birth date, address, Steuer-ID, "Steuernummer: noch nicht vergeben", year, Finanzamt, date and a handwritten signature on the printed letter.

## Check sum

| Block | EUR |
|---|---|
| Job | <amount> |
| Education | <amount> |
| **Work-related expenses** | <amount> |
| Wage | <amount> |
| **Income from employment** | <amount> |
