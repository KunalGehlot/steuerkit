"""Deterministic statement analysis across all years.

Regex detectors flag bookings that matter for a German return (or must NOT be treated as income),
aggregate them per year, infer employment months from salary credits, and run critical checks:
employer reimbursements, costs filed under the wrong year, receipts paid in another year.
SIGNAL_RULES holds the generic detectors; signal_rules(preset) adds a home-country preset's banks,
airlines, brokers and lenders (see steuerkit.countries, which is also where to add your own).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import lru_cache

from steuerkit.countries import CountryPreset
from steuerkit.ingest.statements import Txn
from steuerkit.ledger import Ledger


@dataclass(frozen=True)
class SignalRule:
    id: str
    pattern: str
    direction: str  # in | out | any
    meaning: str
    rule_ref: str  # id in steuerkit.advise.knowledge.RULES


# Money-transfer services. "WiSe 2024/25" (Wintersemester) is not Wise.
_REMITTANCE = (r"\bwise\b(?!\s*\d{2,4}\s*/\s*\d{2,4})|transferwise|remitly|western union|instarem|moneygram|"
               r"\bswift\b|paysend|worldremit")

SIGNAL_RULES: list[SignalRule] = [
    SignalRule("blocked_account", r"fintiba|expatrio|coracle|sperrkonto|blocked account|x-patrio", "any",
               "Blocked-account deposits/payouts are your own money: not income, not deductible. Fees are arguable "
               "study costs.", "BLOCKED_ACCOUNT"),
    SignalRule("transfer_abroad_in", _REMITTANCE, "in",
               "Money from abroad: family gifts are not income; interest/income from foreign accounts is.",
               "FAMILY_TRANSFERS"),
    SignalRule("transfer_abroad_out", _REMITTANCE, "out",
               "Money sent abroad: regular support of needy parents can be deductible (§33a); loan repayments "
               "only for their interest share.", "FOREIGN_SUPPORT"),
    SignalRule("university", r"semesterbeitrag|studierendenwerk|studentenwerk|business school|uni-assist|"
               r"studierendensekretariat|immatrikulation|"
               r"hochschule|universit|studiengeb", "out", "Study costs.", "SECOND_DEGREE"),
    SignalRule("visa_residence", r"ausl(ä|ae)nderbeh(ö|oe)rde|ausl(ä|ae)nderamt|aufenthaltstitel|"
               r"aufenthaltserlaubnis|visum|vfs global|visa fee|konsulat|consulate|embassy|botschaft|blue card|"
               r"blaue karte|b(ü|ue)rgeramt", "out", "Visa/residence fees: arguable as study or job costs.",
               "PRE_ARRIVAL"),
    SignalRule("language_course", r"goethe|\btelc\b|volkshochschule|\bvhs\b|sprachschule|testdaf|deutschkurs|"
               r"sprachkurs|babbel|lingoda", "out", "German courses are generally private (BFH VI R 14/04).",
               "GERMAN_COURSE"),
    SignalRule("flights", r"lufthansa|emirates|qatar airways|turkish airlines|etihad|condor|eurowings|"
               r"ryanair|easyjet|\bklm\b|air france|expedia|kiwi\.com|opodo", "out",
               "Flights: deductible only for the move to start study/job, interviews or study trips; home visits "
               "are private.", "JOB_MOVE"),
    SignalRule("transit", r"deutsche bahn|db vertrieb|bahn\.de|db fernverkehr|flixbus|flixtrain|deutschlandticket|"
               r"db regio|s-bahn|semesterticket|verkehrsverbund|verkehrsbetriebe|nahverkehr|(ö|oe)pnv", "out",
               "Transit: commuting (job or university), interviews, moving.", "WORK_EXPENSES"),
    SignalRule("moving", r"umzug|movers|transporter|\bsixt\b|europcar|man with a van|m(ö|oe)beltransport|makler|"
               r"immobilienscout|wg-gesucht|immowelt", "out",
               "Moving/flat search: job-related moves are deductible; deposits (Kaution) are not.", "JOB_MOVE"),
    SignalRule("rent", r"\bmiete\b|mietzahlung|\brent\b|kaltmiete|warmmiete|nebenkosten|hausverwaltung|"
               r"wohnheim|vonovia|deutsche wohnen", "out",
               "Rent is private, except: §35a lines in the Nebenkostenabrechnung, double household, overlap rent "
               "when moving for a job.", "HOUSEHOLD_35A"),
    SignalRule("health_insurance", r"techniker krankenkasse|\btk\b|\baok\b|barmer|\bdak\b|\bhkk\b|\bikk\b|"
               r"krankenkasse|krankenversicherung|mawista|care concept|dr\.? ?walter|educare|ottonova|"
               r"hanse ?merkur|feather", "out",
               "Health/care insurance: Sonderausgaben — only useful in years with positive income.",
               "SONDERAUSGABEN_LOSS"),
    SignalRule("other_insurance", r"haftpflicht|getsafe|wefox|\bhuk\b|allianz|\bergo\b|cosmosdirekt|\bhdi\b|"
               r"signal iduna|\bdevk\b|rechtsschutz|berufsunf(ä|ae)higkeit|hausrat", "out",
               "Liability/disability = Sonderausgaben; work share of legal insurance = Werbungskosten; "
               "contents insurance = private.", "SONDERAUSGABEN_LOSS"),
    SignalRule("job_search", r"linkedin|\bxing\b|stepstone|bewerbung|indeed|glassdoor|passbild|jobware", "out",
               "Job-search costs (Bewerbungskosten).", "JOB_SEARCH"),
    SignalRule("learning", r"udemy|coursera|pluralsight|o'?reilly|\bedx\b|whizlabs|pearson ?vue|certiport|"
               r"microsoft.{0,20}(exam|pr(ü|ue)fung|certif)|aws training|cloud ?guru|datacamp|kodekloud|"
               r"linux foundation|udacity", "out", "Training/certification: Werbungskosten.", "WORK_EXPENSES"),
    SignalRule("equipment", r"apple store|apple\.com|cyberport|media ?markt|saturn|notebooksbilliger|alternate|"
               r"\bdell\b|lenovo|logitech|conrad|galaxus|computeruniverse", "out",
               "Possible work/study equipment: deductible by work share; computers in full in the year bought.",
               "WORK_EXPENSES"),
    SignalRule("books", r"thalia|hugendubel|kindle|springer|manning|b(ü|ue)cher\.de|medimops", "out",
               "Possible professional literature.", "WORK_EXPENSES"),
    SignalRule("phone_internet", r"vodafone|telekom|\bo2\b|telef(ó|o)nica|1&1|1und1|congstar|aldi talk|fraenk|"
               r"freenet|lebara|lycamobile|winsim|klarmobil|pyur", "out",
               "Phone/internet: work share deductible (flat 20 %, max €20/month).", "WORK_EXPENSES"),
    SignalRule("donations", r"spende|donation|unicef|(ä|ae)rzte ohne grenzen|caritas|diakonie|rotes kreuz|"
               r"red cross|paypal giving|betterplace|wikimedia|greenpeace|amnesty|save the children", "out",
               "Donations: Sonderausgaben; up to €300 a bank statement suffices.", "DONATIONS"),
    SignalRule("tax_help", r"taxfix|wundertax|smartsteuer|steuerberat|lohnsteuerhilfe|\bvlh\b|wiso steuer", "out",
               "Tax software/advice: may be deductible in part as Werbungskosten (§ 9 EStG) — check.",
               "WORK_EXPENSES"),
    SignalRule("household_services", r"helpling|putzhilfe|reinigung|hausmeister|schornstein|gartenpflege|"
               r"handwerker|elektriker|installateur|sanit(ä|ae)r|klempner", "out",
               "Household services/craftsmen: §35a tax reduction on labour cost if paid by transfer.",
               "HOUSEHOLD_35A"),
    SignalRule("medical", r"apotheke|zahnarzt|\barzt\b|(ä|ae)rztin|arztpraxis|optiker|fielmann|apollo optik|"
               r"physiotherap|klinik|krankenhaus", "out",
               "Self-paid medical costs: außergewöhnliche Belastung above a reasonable-burden threshold.",
               "MEDICAL_COSTS"),
    SignalRule("salary", r"gehalt|\blohn\b|salary|bez(ü|ue)ge|entgelt|payroll|verg(ü|ue)tung|werkstudent", "in",
               "Salary credits: shows which employers paid in which months (expect one LStB each).",
               "WERKSTUDENT_REFUND"),
    SignalRule("study_loan", r"education loan|bildungskredit|studienkredit|\bkfw\b|prodigy|mpower|"
               r"darlehen|\bloan\b", "out",
               "Loan payments: only the interest/fees of a study loan are deductible, not repayments.",
               "STUDY_LOAN"),
    SignalRule("reimbursement", r"erstattung|reimburs|spesen|reisekosten|auslagen|expense claim", "in",
               "Reimbursement: an expense refunded by the employer is not deductible.", "REIMBURSED"),
    SignalRule("capital_income", r"zinsgutschrift|\bzinsen\b|dividende|interest|aussch(ü|ue)ttung|"
               r"kapitalertrag|coupon", "in", "Capital income: German banks withhold tax; foreign ones do not.",
               "FOREIGN_CAPITAL"),
    SignalRule("foreign_broker", r"interactive brokers|degiro|etoro|revolut|freetrade|robinhood|binance|coinbase|"
               r"kraken|bitpanda", "any",
               "Broker/crypto platform that may not withhold German tax: income and gains must be declared.",
               "FOREIGN_CAPITAL"),
    SignalRule("unemployment", r"bundesagentur|agentur f(ü|ue)r arbeit|arbeitsagentur|jobcenter", "in",
               "Benefits: Progressionsvorbehalt; above €410 a return is mandatory.", "UNEMPLOYMENT"),
    SignalRule("scholarship", r"stipendium|scholarship|\bdaad\b|deutschlandstipendium|studienstiftung|erasmus",
               "in", "Tax-free scholarship: costs it paid for are not deductible.", "REIMBURSED"),
    SignalRule("tax_office", r"finanzamt|landeshauptkasse|bundeskasse|steuerverwaltung", "any",
               "Tax-office payment or refund: a Bescheid exists for some year.", "LOSS_DEADLINE"),
    SignalRule("own_transfer", r"(ü|ue)bertrag|umbuchung|eigenes konto|own account|tagesgeld|sparkonto|"
               r"trade republic|scalable|n26 space", "any",
               "Own-account transfer or savings move: neutral (not income, not a cost).", "FAMILY_TRANSFERS"),
]
RULE_BY_ID = {r.id: r for r in SIGNAL_RULES}

# rule id -> CountryPreset field whose pattern extends that rule
PRESET_FIELDS: dict[str, str] = {
    "transfer_abroad_in": "bank_patterns",
    "transfer_abroad_out": "bank_patterns",
    "flights": "airline_patterns",
    "foreign_broker": "broker_patterns",
    "study_loan": "lender_patterns",
    "university": "university_patterns",
}


def signal_rules(preset: CountryPreset | None = None) -> list[SignalRule]:
    """The generic rules, extended by a home-country preset's patterns (unchanged without one)."""
    if preset is None:
        return list(SIGNAL_RULES)
    out = []
    for r in SIGNAL_RULES:
        extra = getattr(preset, PRESET_FIELDS.get(r.id, ""), "")
        out.append(replace(r, pattern=f"(?:{r.pattern})|(?:{extra})") if extra else r)
    return out


@lru_cache(maxsize=8)
def _compiled(rules: tuple[SignalRule, ...]) -> list[tuple[SignalRule, re.Pattern[str]]]:
    return [(r, re.compile(r.pattern, re.IGNORECASE)) for r in rules]

_LEGAL = re.compile(r"\b(gmbh|ag|se|kg|co|ltd|limited|inc|s\.?a\.?|r\.?l\.?|e\.?v\.?|bv|plc|pvt|private)\b", re.I)


def norm_cp(s: str) -> str:
    s = _LEGAL.sub(" ", s.lower())
    s = re.sub(r"[^a-zäöüß0-9 ]+", " ", s)
    s = re.sub(r"\b\d{4,}\b", " ", s)
    return " ".join(s.split())[:40] or "(unknown)"


@dataclass
class Hit:
    rule: SignalRule
    txn: Txn


def detect(txns: list[Txn], rules: list[SignalRule] | None = None) -> list[Hit]:
    """Every (rule, booking) match; rules default to the generic SIGNAL_RULES (see signal_rules)."""
    compiled = _compiled(tuple(SIGNAL_RULES if rules is None else rules))
    hits: list[Hit] = []
    for t in txns:
        text = f"{t.counterparty} {t.purpose}"
        for rule, rx in compiled:
            if (rule.direction == "in" and t.amount <= 0) or (rule.direction == "out" and t.amount >= 0):
                continue
            if rx.search(text):
                hits.append(Hit(rule, t))
    # an employer refunding an expense is not pay, and a blocked-account payout is never salary
    not_pay = {h.txn.ref for h in hits if h.rule.id in ("reimbursement", "blocked_account", "transfer_abroad_in")}
    return [h for h in hits if not (h.rule.id == "salary" and h.txn.ref in not_pay)]


@dataclass
class SignalSummary:
    year: int
    rule_id: str
    n: int
    total: float
    months: int
    top: list[tuple[str, float, int]] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)
    currency: str = "EUR"  # amounts are never added across currencies

    def line(self) -> str:
        top = ", ".join(f"{name} {tot:.2f} ({n}x)" for name, tot, n in self.top)
        return (f"{self.rule_id}: {self.n} bookings, total {self.total:.2f} {self.currency} over {self.months} month(s); "
                f"top: {top}; refs {', '.join(self.refs)}")


def summarize(hits: list[Hit]) -> list[SignalSummary]:
    groups: dict[tuple[int, str, str], list[Txn]] = defaultdict(list)
    for h in hits:
        if h.txn.date:
            groups[(h.txn.date.year, h.rule.id, h.txn.currency)].append(h.txn)
    out = []
    for (year, rid, cur), txns in sorted(groups.items()):
        by_cp: dict[str, list[float]] = defaultdict(list)
        for t in txns:
            by_cp[norm_cp(t.counterparty or t.purpose)].append(t.amount)
        top = sorted(((cp, sum(v), len(v)) for cp, v in by_cp.items()), key=lambda x: -abs(x[1]))[:3]
        out.append(SignalSummary(
            year=year, rule_id=rid, currency=cur, n=len(txns), total=round(sum(t.amount for t in txns), 2),
            months=len({(t.date.year, t.date.month) for t in txns if t.date}),
            top=[(cp, round(tot, 2), n) for cp, tot, n in top], refs=[t.ref for t in txns[:6]]))
    return out


def counterparty_table(txns: list[Txn], year: int, top_n: int = 40, recurring_extra: int = 20) -> list[str]:
    """The year's money flows grouped by counterparty: biggest first, plus anything recurring."""
    groups: dict[tuple[str, int, str], list[Txn]] = defaultdict(list)
    for t in txns:
        if t.date and t.date.year == year:
            groups[(norm_cp(t.counterparty or t.purpose), 1 if t.amount > 0 else -1, t.currency)].append(t)
    rows = []
    for (cp, sign, cur), ts in groups.items():
        months = len({t.date.month for t in ts if t.date})
        sample = next((" ".join(t.purpose.split())[:70] for t in ts if t.purpose.strip()), "")
        rows.append((abs(sum(t.amount for t in ts)), months, cp, sign, ts, sample, cur))
    chosen: list[tuple] = []
    for cur in sorted({r[6] for r in rows}, key=lambda c: (c != "EUR", c)):  # sizes of different currencies
        part = sorted((r for r in rows if r[6] == cur), key=lambda r: -r[0])  # are not comparable: rank apart
        chosen += part[:top_n] + [r for r in part[top_n:] if r[1] >= 3][:recurring_extra]
    return [f"{'IN ' if r[3] > 0 else 'OUT'} {r[2]} | {r[0]:.2f} {r[6]} | {len(r[4])}x in {r[1]} month(s) | "
            f"e.g. {r[5]} | ref {r[4][0].ref}" for r in chosen]


def employment_months(hits: list[Hit]) -> dict[int, dict[str, list[int]]]:
    out: dict[int, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    reimbursed = {h.txn.ref for h in hits if h.rule.id == "reimbursement"}  # expense refunds aren't pay
    for h in hits:
        if h.rule.id == "salary" and h.txn.date and h.txn.ref not in reimbursed:
            out[h.txn.date.year][norm_cp(h.txn.counterparty or h.txn.purpose)].add(h.txn.date.month)
    return {y: {cp: sorted(m) for cp, m in d.items()} for y, d in out.items()}


def reimbursement_pairs(txns: list[Txn], days: int = 60) -> list[tuple[Txn, Txn]]:
    rx = re.compile(RULE_BY_ID["reimbursement"].pattern, re.I)
    outs = [t for t in txns if t.amount < 0 and t.date]
    pairs = []
    for t in txns:
        if t.amount > 0 and t.date and rx.search(f"{t.counterparty} {t.purpose}"):
            for o in outs:
                if o.currency == t.currency and abs(abs(o.amount) - t.amount) < 0.01 and timedelta(0) <= (t.date - o.date) <= timedelta(days):
                    pairs.append((t, o))
                    break
    return pairs


def year_boundary_issues(ledgers: dict[int, Ledger]) -> list[str]:
    issues = []
    for year, led in sorted(ledgers.items()):
        by_id = {f.id: f for f in led.facts}
        for f in led.facts:
            if f.status not in ("proposed", "confirmed") or not f.date:
                continue
            if int(f.date[:4]) != year and f.unit == "EUR":
                issues.append(f"{year}/{f.id} {f.label} is dated {f.date} but sits in the {year} ledger — costs "
                              f"count in the year they were paid (§11 EStG).")
            for lid in f.linked:
                s = by_id.get(lid)
                if s and s.date and s.date[:4] != f.date[:4]:
                    issues.append(f"{year}/{f.id} {f.label}: invoice {f.date}, paid {s.date} ({lid}) — "
                                  f"claim it in {s.date[:4]}.")
    return issues


@dataclass
class Analysis:
    summaries: list[SignalSummary]
    employment: dict[int, dict[str, list[int]]]
    reimbursements: list[tuple[Txn, Txn]]
    boundary: list[str]
    counterparties: dict[int, list[str]]


def analyse(txns: list[Txn], years: list[int], ledgers: dict[int, Ledger],
            rules: list[SignalRule] | None = None) -> Analysis:
    hits = detect(txns, rules)
    return Analysis(
        summaries=[s for s in summarize(hits) if s.year in years],
        employment={y: m for y, m in employment_months(hits).items() if y in years},
        reimbursements=[(i, o) for i, o in reimbursement_pairs(txns) if o.date and o.date.year in years],
        boundary=year_boundary_issues(ledgers),
        counterparties={y: counterparty_table(txns, y) for y in years},
    )


def legend(rules: list[SignalRule] | None = None) -> str:
    return "\n".join(f"- {r.id} ({r.direction}): {r.meaning} [rule {r.rule_ref}]"
                     for r in (SIGNAL_RULES if rules is None else rules))
