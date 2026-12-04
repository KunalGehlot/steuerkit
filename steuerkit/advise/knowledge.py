"""Rulebook for the advisor: trigger -> mechanism -> evidence -> what to ask, with legal basis and a source.

kind:      saving | obligation (must be declared, may cost money) | guard (stops a wrong claim) | procedure
certainty: settled (law / BFH / administrative practice) | arguable (no clear ruling: claim, keep proof, accept rejection)
Every statutory figure in the rule texts is a {placeholder} filled from steuerkit.law (sourced per year); the
prose holds no number of its own. Taxfix applies the actual tax computation.
Last checked: November 2026.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable

from steuerkit import law


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    kind: str
    certainty: str
    when: str
    mechanism: str
    evidence: str
    ask: str
    basis: str
    source: str
    taxfix: str = ""


# ---- statutory figures, rendered from steuerkit.law for every year it covers ----
def _eur(v: float) -> str:
    return f"€{v:,.0f}" if float(v).is_integer() else f"€{v:,.2f}"


def _pct(v: float) -> str:
    return f"{v:g} %"


def _years(key: str) -> list[int]:
    return [y for y in range(2000, 2100) if law.has(key, y)]


def _runs(years: list[int], text_of: Callable[[int], str]) -> str:
    """'2023-2026 X; 2027 Y': the value per year, equal neighbouring years joined as a range."""
    runs: list[list] = []
    for y in years:
        text = text_of(y)
        if runs and runs[-1][2] == text and runs[-1][1] == y - 1:
            runs[-1][1] = y
        else:
            runs.append([y, y, text])
    return "; ".join(f"{a}" + (f"-{b}" if b != a else "") + f" {t}" for a, b, t in runs)


def _series(key: str, fmt: Callable[[float], str] = _eur) -> str:
    return _runs(_years(key), lambda y: fmt(law.value(key, y)))


def _combined(*parts: tuple[str, Callable[[float], str]]) -> str:
    """Several keys shown together per year, a daily amount with its yearly maximum."""
    years = sorted(set.intersection(*(set(_years(k)) for k, _ in parts)))
    return _runs(years, lambda y: ", ".join(f(law.value(k, y)) for k, f in parts))


def _group_text() -> str:
    parts = []
    for n in range(1, 5):
        key = f"unterhalt_laendergruppe_{n}_fraction"
        parts.append(f"group {n}: " + _series(key, lambda v: f"{v * 100:g} % of the maximum"))
    return ", ".join(parts)


FIGURES: dict[str, str] = {
    "grundfreibetrag": _series("grundfreibetrag"),
    "unterhalt_hoechstbetrag": _series("unterhalt_hoechstbetrag"),
    "unterhalt_gruppen": _group_text(),
    "homeoffice": _combined(("homeoffice_per_day", lambda v: f"{_eur(v)}/day"),
                            ("homeoffice_max_year", lambda v: f"max {_eur(v)}/year")),
    "telekom": _combined(("telekom_pauschal_percent", lambda v: f"flat {_pct(v)}"),
                         ("telekom_pauschal_max_month", lambda v: f"max {_eur(v)}/month")),
    "rate_35a": _series("35a_rate", _pct),
    "spenden_beleg": _series("spenden_simplified_proof_limit"),
    "nebeneinkuenfte": _series("veranlagung_trigger_nebeneinkuenfte_46_2_nr1"),
}


def _render(r: Rule) -> Rule:
    """Fill the {placeholders} of every text field with the sourced figures."""
    fields = ("title", "when", "mechanism", "evidence", "ask", "basis", "taxfix")
    return replace(r, **{f: getattr(r, f).format_map(FIGURES) for f in fields})


_RULE_TEMPLATES: list[Rule] = [
    Rule("SECOND_DEGREE", "Master's after a completed first degree = deductible study costs", "saving", "settled",
         "German study (master's degree, MBA) began after a completed first degree (bachelor or equivalent — a "
         "completed foreign degree is a completed first education too; keep the certificate).",
         "Costs are vorweggenommene Werbungskosten without a cap. They first offset income of the same year "
         "(e.g. Werkstudent pay). By law any excess is first carried back (§10d Abs. 1), and only the rest is "
         "carried forward and set against later salary, which refunds wage tax in the first job year(s). For loss "
         "years from 2022 the carry-back goes to the two previous years and is deducted from their Gesamtbetrag der "
         "Einkünfte \"vorrangig vor Sonderausgaben, außergewöhnlichen Belastungen und sonstigen "
         "Abzugsbeträgen\", even if those years owed no tax, so earlier part-time income can use it up without any "
         "benefit; on application the carry-back is waived, but only entirely (\"insgesamt\"). First-degree costs, by contrast, are capped Sonderausgaben "
         "with no carryforward.",
         "Tuition and Semesterbeitrag payments, enrolment certificates, laptop/books/printing/thesis, travel to "
         "university, relocation to the study location, uni-assist/APS fees, interest on study loans, study trips, "
         "internships within the programme.",
         "First degree completion date; programme start/end; tuition per year by payment date; who paid "
         "(own account, loan, or parents directly — keep invoices in your name); scholarships covering costs.",
         "§9 Abs. 6 EStG; §10d EStG; BFH VI R 17/20",
         "https://www.steuerzahler.de/fileadmin/user_upload/Info-Service/2024/Nr._12_Steuern_und_Studium.pdf",
         "Taxfix supports second-degree costs and asks for a loss determination when income is low."),
    Rule("UNI_COMMUTE", "University as first place of work during full-time study", "saving", "settled",
         "Full-time second degree.",
         "The university counts as 'erste Tätigkeitsstätte': commuting days give the distance allowance, or the "
         "actual public-transport cost (Semesterticket/Deutschlandticket) if higher.",
         "Distance home–university, days attended, ticket costs.",
         "Distance in km, days per week on campus per semester, ticket prices.",
         "§9 Abs. 4 Satz 8 EStG; §9 Abs. 2 EStG", "https://taxfix.de/steuererklaerung-studenten/",
         "Taxfix asks for study commute."),
    Rule("LOSS_DEADLINE", "Loss determination window: 7 years if no Bescheid exists", "procedure", "settled",
         "Study years without any income tax assessment.",
         "A return for such a year doubles as the application for a Verlustfeststellung, possible up to 7 years "
         "after the year. If a Steuerbescheid already exists for that year, costs/losses can only be added while it "
         "can still be changed (Einspruch within one month), otherwise it's too late. A late determination under §181 "
         "Abs. 5 AO does not rescue a missed window: §10d Abs. 4 Satz 6 EStG allows it only \"wenn die zuständige "
         "Finanzbehörde die Feststellung des Verlustvortrags pflichtwidrig unterlassen hat\".",
         "Per year: was a return filed, was a Bescheid received (refunds from 'Finanzamt' on the statements hint "
         "at one).",
         "For each study year: filed? Bescheid received? date of Bescheid?",
         "§10d Abs. 4 EStG (Satz 6: §181 Abs. 5 AO only where the Finanzamt failed in its duty)",
         "https://taxfix.de/ratgeber/dokumente-fristen/steuererklaerung-rueckwirkend-abgeben/",
         "The Finanzamt determines the loss from the return of the loss year and carries it forward. Taxfix asks how to use a loss of the year being filed (carry back or forward) but does not know losses of other years, so a later year's refund estimate ignores them and the Finanzamt applies the determined loss afterwards; file the earliest loss year first. Check which years the app offers; it usually offers the last four."),
    Rule("VOLUNTARY_DEADLINE", "Voluntary return: 4 years", "procedure", "settled",
         "Employees without a filing obligation.",
         "Refunds of withheld wage tax are only possible within 4 years; the deadline cannot be extended.",
         "Lohnsteuerbescheinigung of that year.", "", "§169 AO; §46 Abs. 2 Nr. 8 EStG",
         "https://service.berlin.de/dienstleistung/325685/", "The return for year Y can be filed until 31 December of Y+4; Taxfix usually offers the last four years."),
    Rule("WERKSTUDENT_REFUND", "Student-job wage tax is often fully refundable", "saving", "settled",
         "Werkstudent or other taxed student jobs (not Minijob).",
         "Monthly withholding assumes that month's pay all year, so irregular or peak months over-withhold. If the "
         "year's taxable income stays below the basic allowance ({grundfreibetrag}), all wage tax comes "
         "back. Study costs in the same year reduce that income further. Minijob pay (flat-taxed) is not part of "
         "the return.",
         "Lohnsteuerbescheinigung per employer per year; salary credits on statements.",
         "Every employer per year (and whether each issued a Lohnsteuerbescheinigung).",
         "§46 Abs. 2 Nr. 8 EStG; §32a EStG",
         "https://www.lto.de/recht/hintergruende/h/steuerrecht-2024-aenderungen-steuererklaerung-2025-grundfreibetrag",
         "Taxfix reads the Lohnsteuerbescheinigung."),
    Rule("PARTIAL_YEAR_JOB", "First job starting mid-year over-withholds", "saving", "settled",
         "Full-time job started during the year (e.g. October).",
         "Wage tax was withheld as if the monthly salary ran all year; the annual assessment uses actual annual "
         "income, so the excess comes back. A carried-forward study loss is offset first.",
         "Lohnsteuerbescheinigung; start date.", "Start date; any income before it in that year.",
         "§38a, §39b EStG", ""),
    Rule("ARRIVAL_YEAR", "Year of arrival: foreign income before arrival raises the rate", "obligation", "settled",
         "Moved to Germany during the year and earned income abroad earlier that year.",
         "That income isn't taxed in Germany but must be declared: it raises the rate on German income "
         "(Progressionsvorbehalt). With no positive German income (loss year) it usually changes nothing.",
         "Foreign salary slips/tax statement for the months before arrival.",
         "Foreign income before arrival (gross, in EUR, and costs against it).",
         "§32b Abs. 1 Nr. 2 EStG",
         "https://www.iww.de/lgp/archiv/lohnsteuer-progressionsvorbehalt-bei-weg-zuzug-im-jahr-f2562",
         "Taxfix supports part-year residents."),
    Rule("PRE_ARRIVAL", "Costs paid before moving: limited", "guard", "arguable",
         "Application/visa/flight/deposit costs paid while still living abroad.",
         "Before unlimited tax liability began, deductions are restricted; costs in the arrival year before the move "
         "may still count. Record the payment date and claim only what was paid after (or in the year of) arrival; "
         "let Taxfix/the Finanzamt decide the rest.",
         "Payment dates vs. arrival date.", "Payment date of each pre-arrival cost.",
         "§50 EStG; §2 Abs. 7 EStG",
         "https://forum.elster.de/anwenderforum/forum/elster-webanwendungen/mein-elster/468804-geltendmachung-von-studienkosten-und-verlustvortrag-2020-bei-auslandsaufenthalt?p=468805"),
    Rule("FOREIGN_CAPITAL", "Foreign interest, dividends, gains must be declared", "obligation", "settled",
         "Accounts, fixed deposits, funds or brokers abroad, or platforms that don't withhold "
         "German tax, after becoming resident.",
         "Worldwide capital income is taxable in Germany at the flat rate (saver's allowance applies). Foreign "
         "withholding tax is credited up to the rate in the double-tax treaty with the source country. Interest "
         "that is tax-free in the source country is still taxable in Germany. Undeclared income is the main audit "
         "risk for immigrants. It goes on Anlage KAP (\"Kapitalerträge, die nicht dem inländischen Steuerabzug "
         "unterlegen haben\", with the foreign tax under \"Anrechenbare noch nicht angerechnete ausländische "
         "Steuern\"), not on Anlage AUS.",
         "Interest certificates, broker annual statements, certificates of tax withheld abroad.",
         "Per year: foreign interest/dividends/gains in EUR and tax withheld abroad.",
         "§20, §32d Abs. 3 and 5 EStG (credit of foreign tax on capital income); double-tax treaty with the "
         "source country",
         "https://www.gesetze-im-internet.de/estg/__32d.html"),
    Rule("FOREIGN_SUPPORT", "Support for needy relatives abroad", "saving", "settled",
         "Regular transfers to parents/grandparents (direct line) abroad who have little income and assets.",
         "Außergewöhnliche Belastung up to the maximum per person ({unterhalt_hoechstbetrag}), "
         "reduced by the recipient country's group in the BMF Ländergruppeneinteilung ({unterhalt_gruppen}) "
         "and by the recipient's own income; "
         "an income-based 'Opfergrenze' can cap it further. From 2025 only bank transfers to the recipient's own "
         "account count. A transfer only covers the month it was made and later months, never earlier ones.",
         "Transfer receipts to the recipient's account, bilingual Unterhaltserklärung, proof of the recipient's "
         "income/assets.",
         "Who receives it, relationship, their income and assets, transfer dates/amounts, recipient account in "
         "their name, other people contributing.",
         "§33a Abs. 1 EStG (Satz 12 since 2025); BMF Ländergruppeneinteilung",
         "https://www.lohnsteuer-kompakt.de/steuerwissen/unterhaltsleistungen-ab-2025-nur-noch-bankueberweisung-zulaessig/",
         "Check whether Taxfix offers 'Unterhalt'; otherwise Anlage Unterhalt in ELSTER."),
    Rule("JOB_MOVE", "Moving for a job", "saving", "settled",
         "Changed city/flat to start a job (e.g. study town → new employer).",
         "Transport, travel, overlapping rent for a limited time, broker fees for a rental, plus a flat allowance "
         "for other moving costs. Reimbursed parts don't count.",
         "Moving invoices, rental contracts with dates, employer reimbursements.",
         "Move date, from/to, costs, overlapping rent months, employer reimbursement.",
         "§9 Abs. 1 Satz 1 EStG; BUKG", ""),
    Rule("JOB_SEARCH", "Job-search costs after studying", "saving", "settled",
         "Applied for jobs (with or without success).",
         "Bewerbungskosten are Werbungskosten: interview travel, application photos/printing/postage, job-portal "
         "premium memberships, certified translations for applications.",
         "Receipts, interview invitations, bookings.", "Number of applications, interview trips, portal fees.",
         "§9 Abs. 1 EStG", "https://www.steuerzahler.de/fileadmin/user_upload/Info-Service/2024/Nr._12_Steuern_und_Studium.pdf"),
    Rule("RECOGNITION", "Recognition/translation of foreign degrees", "saving", "arguable",
         "Paid for credential evaluation (ZAB), certified translations or apostilles to apply for study or jobs.",
         "Costs caused by the career/study are Werbungskosten.", "Invoices.", "What was evaluated/translated and why.",
         "§9 Abs. 1 EStG", ""),
    Rule("GERMAN_COURSE", "German courses are not deductible", "guard", "settled",
         "German language courses (Goethe, VHS, telc …).",
         "For foreigners living in Germany these are private costs even if needed for a job. Only courses tailored "
         "to a specific job, or other foreign languages the job needs, can count.",
         "", "", "§12 Nr. 1 EStG; BFH VI R 14/04", "https://www.asyl.net/rsdb/M13009"),
    Rule("BLOCKED_ACCOUNT", "Blocked account: payouts are own money; fees arguable", "guard", "arguable",
         "Sperrkonto (Fintiba, Expatrio, Coracle …).",
         "Deposits and monthly payouts are neither income nor costs. Opening/monthly fees (and visa fees) were caused "
         "by the study and can be claimed as study costs; no ruling found, so expect possible rejection — low value.",
         "Provider fee statements.", "Provider, fees per year.", "§9 Abs. 1 EStG", ""),
    Rule("FAMILY_TRANSFERS", "Gifts and own transfers are not income", "guard", "settled",
         "Money from parents/family, transfers between own accounts.",
         "Not income for income tax; don't declare them as income and don't let a classifier count them.",
         "", "", "§2 Abs. 1 EStG (closed list of income types)", ""),
    Rule("SONDERAUSGABEN_LOSS", "Insurance and donations don't carry forward", "procedure", "settled",
         "Health/care insurance (student or incoming insurance), liability insurance, donations.",
         "Sonderausgaben are deducted after income is netted; in loss years they are simply lost and never increase "
         "a carryforward. Collect them for years with positive income (salary years); in study years focus on "
         "Werbungskosten.", "Insurance annual certificates.", "", "§10, §10d EStG", ""),
    Rule("STUDY_LOAN", "Study-loan interest", "saving", "settled",
         "Second degree financed by a loan (home-country education loans included).",
         "Interest and fees (not repayments) are study costs in the year paid.",
         "Loan statements showing interest per year, in EUR.", "Lender, interest paid per year, who paid it.",
         "§9 Abs. 1 Satz 3 Nr. 1 EStG", ""),
    Rule("TIMING", "Costs count in the year paid", "guard", "settled", "Any cost.",
         "The payment (bank) date decides the year, not the invoice date; recurring payments within ~10 days around "
         "New Year belong to the year they're for.", "Bank dates.", "", "§11 EStG", ""),
    Rule("REIMBURSED", "Reimbursed or scholarship-funded costs don't count", "guard", "settled",
         "Employer reimbursements, tax-free scholarships, tax-free job ticket.",
         "Only costs you bear yourself are deductible; a tax-free scholarship reduces the study costs it paid for.",
         "Reimbursement statements, scholarship letters.", "Amounts reimbursed or funded.", "§3 Nr. 44, §3c EStG", ""),
    Rule("WORK_EXPENSES", "Employee work expenses", "saving", "settled", "Employment years.",
         "Home-office day allowance ({homeoffice}), commute allowance, work equipment (computers in full in "
         "the year bought), phone/internet share ({telekom}), professional literature, "
         "certifications, tax software including the Taxfix fee.",
         "Receipts; days at home vs. office.", "Home-office days, office days, distance, equipment bought.",
         "§9 EStG; §4 Abs. 5 Nr. 6c EStG", "https://taxfix.de/steuertipps/steuersoftware-kostenlos"),
    Rule("MEDICAL_COSTS", "Self-paid medical costs", "saving", "settled",
         "Self-paid medical costs: prescribed treatment, medicines, glasses, dentist.",
         "They are außergewöhnliche Belastungen and reduce tax only above the zumutbare Belastung, a share of "
         "income that depends on income, family status and children.",
         "Receipts and prescriptions.", "Amounts paid per year, and whether insurance reimbursed them.",
         "§33 EStG", "https://www.gesetze-im-internet.de/estg/__33.html"),
    Rule("HOUSEHOLD_35A", "Household services and craftsmen (tenants too)", "saving", "settled",
         "Nebenkostenabrechnung shows caretaker/cleaning/garden/chimney costs, or you paid craftsmen.",
         "{rate_35a} of the labour share reduces tax directly; must be paid by transfer.",
         "Nebenkostenabrechnung with §35a breakdown, invoices.", "Your share per year.", "§35a EStG", ""),
    Rule("DONATIONS", "Donations", "saving", "settled", "Donations to recognised charities.",
         "Sonderausgaben; up to {spenden_beleg} per donation a bank statement suffices, above that a donation receipt.",
         "Bank statement / Zuwendungsbestätigung.", "", "§10b EStG; §50 EStDV", ""),
    Rule("UNEMPLOYMENT", "Benefits raise the rate and can make filing mandatory", "obligation", "settled",
         "Arbeitslosengeld or other wage-replacement benefits.",
         "Tax-free but subject to Progressionsvorbehalt; above {nebeneinkuenfte} a return is mandatory.",
         "Leistungsbescheid / annual certificate.", "Amounts and periods.", "§32b, §46 Abs. 2 Nr. 1 EStG", ""),
]

RULES: list[Rule] = [_render(r) for r in _RULE_TEMPLATES]
RULE_IDS = {r.id for r in RULES}


def rulebook_text() -> str:
    out = []
    for r in RULES:
        out.append(f"[{r.id}] {r.title} ({r.kind}, {r.certainty})\n"
                   f"  when: {r.when}\n  mechanism: {r.mechanism}\n"
                   + (f"  evidence: {r.evidence}\n" if r.evidence else "")
                   + (f"  ask: {r.ask}\n" if r.ask else "")
                   + f"  basis: {r.basis}" + (f"\n  taxfix: {r.taxfix}" if r.taxfix else ""))
    return "\n".join(out)


def rule(rule_id: str) -> Rule | None:
    return next((r for r in RULES if r.id == rule_id), None)
