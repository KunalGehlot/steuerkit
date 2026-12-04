"""Guided intake: ask only what the ledger, an earlier return.yaml and your profile cannot answer.

The answers go to ``work/<year>/return.yaml`` (a ``TaxReturn``). One question per line; a blank answer keeps the
shown value (or skips), ``?`` explains the question. Re-running reads the existing file first, so earlier answers
stay. It never asks for or stores identifiers (Steuer-ID, IBAN, Steuernummer, names, birth dates, addresses).
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Callable

from steuerkit.advise.profile import load_profile
from steuerkit.bridge import return_from_ledger
from steuerkit.config import Config, load_config
from steuerkit.ledger import Ledger
from steuerkit.model import LANDS, Business, Child, Person, Rental, TaxReturn, dump_return, load_return
from steuerkit.numbers import parse_number

HELP: dict[str, str] = {
    "filing": "single = you file alone (Einzelveranlagung); joint = married or registered partners file one "
              "return together (Zusammenveranlagung).",
    "land": "The federal state you lived in on 31 December; it sets the church tax rate. Codes: " + ", ".join(LANDS) + ".",
    "church": "Are you a member of a church that collects church tax (Kirchensteuer), e.g. Catholic or Protestant?",
    "children": "Children for whom you received Kindergeld or the child allowance in this year.",
    "birth_year": "Only the year of birth; it decides the age rules.",
    "kg_months": "Months in the year with Kindergeld entitlement (0-12).",
    "education": "Aged 18-24 and in school, studies or training (Ausbildung).",
    "childcare": "Childcare costs you paid (Kinderbetreuungskosten): daycare, after-school care, au pair; bank transfer, "
                 "invoice needed. Leave out food.",
    "school_fees": "Schulgeld for a recognised private or international school, without boarding and meals.",
    "lives_with": "Which of you the child lives with. 'both' if you file together and the child lives in your home.",
    "single_parent": "Entlastungsbetrag für Alleinerziehende: you are single, have a child in your household and no "
                     "other adult lives there (a partner or friend would rule it out).",
    "disability": "Your degree of disability (Grad der Behinderung, GdB, 0-100) from your Schwerbehindertenausweis; 0 if none.",
    "pflegegrad": "Pflegegrad (1-5) of a person you care for at home without pay; 0 if none.",
    "car": "Do you drive to work by car (own or company car)? The yearly cap of the commute allowance then does not apply.",
    "krankengeld": "Does your statutory health insurance include Krankengeld (sick pay)? Usually yes for employees; "
                   "it lowers the deductible health insurance share.",
    "loss": "A loss carried forward from the last Verlustfeststellungsbescheid (Bescheid über die gesonderte "
            "Feststellung des verbleibenden Verlustvortrags). Use the amount at the end of the previous year; 0 if none.",
    "elterngeld": "Elterngeld received in the year (tax-free, but raises your tax rate: Progressionsvorbehalt).",
    "alg1": "Arbeitslosengeld I received in the year (tax-free, but raises your tax rate).",
    "krankengeld_amt": "Krankengeld received from your health insurer in the year (raises your tax rate).",
    "capital": "Capital income per bank certificate (Jahressteuerbescheinigung): interest, dividends, gains, before "
               "the Sparer-Pauschbetrag. Add up all domestic banks and brokers.",
    "kest": "Kapitalertragsteuer (withholding tax) the bank withheld, per certificate.",
    "sparer": "The part of the Sparer-Pauschbetrag (saver's allowance) your banks already used, per certificate.",
    "guenstiger": "Günstigerprüfung: the Finanzamt taxes capital income at the flat 25 % unless your personal rate is "
                  "lower, then it refunds the difference. Say yes if your total income is low; it costs nothing.",
    "business": "Freelance or trade income (Anlage S / G) with a simple profit statement (EÜR).",
    "receipts": "Betriebseinnahmen: money received for the business in the year.",
    "bexpenses": "Betriebsausgaben: business costs paid in the year.",
    "klein": "Kleinunternehmer (§ 19 UStG): you charge no VAT and use the small-business rule.",
    "rental": "A let property (Anlage V). It is only roughly estimated here and must be checked before filing.",
    "rent_income": "Rent received in the year (cold rent).",
    "allocations": "Utility costs (Nebenkosten) the tenant paid you.",
    "rexpenses": "All costs of the property together: depreciation, interest, maintenance, other.",
    "minijob": "Labour costs for a household Minijob (Haushaltshilfe) you employ (§ 35a Abs. 1). The bank-transfer "
               "rule applies only to household services and craftsmen (Abs. 2 and 3), not to the Minijob.",
    "disability_marks": "Merkzeichen in your Schwerbehindertenausweis, as a comma list from G, aG, Bl, TBl, H "
                        "(for example 'G, H'); blank for none. They can raise the allowance or the commute rules.",
    "employer_subsidy": "Tax-free employer subsidy to your private health and care insurance "
                        "(Lohnsteuerbescheinigung Nr. 24); 0 if none. It reduces the premiums you can deduct.",
    "services": "Household services (cleaning, gardening, caretaker): labour only, paid by bank transfer (§ 35a).",
    "craftsmen": "Craftsmen (Handwerkerleistungen): labour, machine and travel costs only, not material; paid by transfer.",
    "donations": "Donations to recognised charities (Spenden), proof by receipt or bank statement.",
    "party": "Donations to political parties (Parteispenden).",
    "church_paid": "Church tax paid directly (not through wage tax), for example on a back payment.",
}

NEXT = ("steuerkit estimate {path}", "steuerkit package {path} --target elster")


class _Asker:
    """Prompting helpers: blank keeps the shown value, '?' explains."""

    def __init__(self, inp: Callable[[str], str], out: Callable[[str], None]):
        self.inp, self.out = inp, out

    def _raw(self, prompt: str, help_key: str) -> str:
        while True:
            s = self.inp(prompt).strip()
            if s == "?":
                self.out(HELP.get(help_key, "No extra explanation for this one."))
                continue
            return s

    def text(self, prompt: str, help_key: str, current: str, *, valid: Callable[[str], bool] = lambda s: True) -> str:
        while True:
            s = self._raw(f"{prompt} [{current or '-'}]: ", help_key)
            if not s:
                return current
            s = s.upper() if len(s) <= 3 else s
            if valid(s):
                return s
            self.out("  That is not an allowed value; try again or ? for help.")

    def number(self, prompt: str, help_key: str, current: float, *, integer: bool = False,
               lo: float = 0, hi: float | None = None) -> float:
        while True:
            s = self._raw(f"{prompt} [{current:g}]: ", help_key)
            if not s:
                return current
            n = parse_number(s)
            if n is not None and n >= lo and (hi is None or n <= hi):
                return int(round(n)) if integer else n
            self.out("  Please enter a number" + (f" between {lo:g} and {hi:g}" if hi is not None else "") + ".")

    def marks(self, prompt: str, help_key: str, current: list[str]) -> list[str]:
        allowed = {m.lower(): m for m in ("G", "aG", "Bl", "TBl", "H")}
        while True:
            s = self._raw(f"{prompt} [{', '.join(current) or '-'}]: ", help_key)
            if not s:
                return current
            if s in ("-", "0"):
                return []
            got = [allowed.get(x.strip().lower()) for x in s.replace(";", ",").split(",") if x.strip()]
            if got and all(got):
                return list(dict.fromkeys(m for m in got if m))
            self.out("  Allowed marks: G, aG, Bl, TBl, H (comma-separated); try again or ? for help.")

    def yes_no(self, prompt: str, help_key: str, current: bool) -> bool:
        while True:
            s = self._raw(f"{prompt} (y/n) [{'y' if current else 'n'}]: ", help_key).lower()
            if not s:
                return current
            if s in ("y", "yes", "j", "ja"):
                return True
            if s in ("n", "no", "nein"):
                return False
            self.out("  Please answer y or n.")


def _set_filing(ret: TaxReturn, filing: str) -> TaxReturn:
    if filing == ret.filing:
        return ret
    persons = list(ret.persons)
    if filing == "joint" and len(persons) == 1:
        persons.append(Person(id="B"))
    if filing == "single":
        persons = persons[:1]
    return ret.model_copy(update={"filing": filing, "persons": persons,
                                  "single_parent": ret.single_parent and filing == "single"})


def _ask_children(a: _Asker, ret: TaxReturn) -> list[Child]:
    n = int(a.number("Number of children with Kindergeld this year (Kinder)", "children", len(ret.children),
                     integer=True, hi=20))
    kids = list(ret.children[:n])
    for i in range(n):
        old = kids[i] if i < len(kids) else None
        tag = f"Child {i + 1}"
        year = int(a.number(f"{tag}: birth year (Geburtsjahr)", "birth_year", old.birth_year if old else 0,
                            integer=True, lo=1990, hi=ret.year))
        if not year:
            return kids[:i]
        base = old or Child(birth_year=year)
        kids_i = base.model_copy(update={
            "birth_year": year,
            "kindergeld_months": int(a.number(f"{tag}: months of Kindergeld (Kindergeld-Monate)", "kg_months",
                                              base.kindergeld_months, integer=True, hi=12)),
            "in_education": a.yes_no(f"{tag}: in school, studies or training, aged 18-24 (in Ausbildung)",
                                     "education", base.in_education),
            "childcare_costs": a.number(f"{tag}: childcare costs paid in EUR (Kinderbetreuungskosten)", "childcare",
                                        base.childcare_costs),
            "school_fees": a.number(f"{tag}: school fees in EUR (Schulgeld)", "school_fees", base.school_fees),
        })
        if ret.filing == "joint":
            lw = a.text(f"{tag}: lives with both / A / B (wohnt bei)", "lives_with", base.lives_with,
                        valid=lambda s: s in ("both", "A", "B"))
            kids_i = kids_i.model_copy(update={"lives_with": lw})
        if old:
            kids[i] = kids_i
        else:
            kids.append(kids_i)
    return kids


def _ask_person(a: _Asker, p: Person, ret: TaxReturn) -> Person:
    who = f"[{p.name}] " if ret.filing == "joint" else ""
    p = p.model_copy(deep=True)
    p.church_member = a.yes_no(f"{who}Church member, pays church tax (Kirchenmitglied)", "church", p.church_member)
    p.disability_degree = int(a.number(f"{who}Degree of disability, 0 if none (GdB)", "disability",
                                       p.disability_degree, integer=True, hi=100))
    if p.disability_degree > 0:
        p.disability_marks = a.marks(f"{who}Merkzeichen (G, aG, Bl, TBl, H; comma-separated)", "disability_marks",
                                     list(p.disability_marks))  # type: ignore[arg-type]
    p.care_for_pflegegrad = int(a.number(f"{who}Pflegegrad of a person you care for at home, 0 if none", "pflegegrad",
                                         p.care_for_pflegegrad, integer=True, hi=5))
    p.work_expenses.commute_by_car = a.yes_no(f"{who}Commute by car (mit dem Auto zur Arbeit)", "car",
                                              p.work_expenses.commute_by_car)
    if p.private_health > 0:
        for i, emp in enumerate(p.employments, 1):
            emp.private_health_employer_subsidy = a.number(
                f"{who}Tax-free employer subsidy to private health insurance in EUR, employer {i} (Nr. 24)",
                "employer_subsidy", emp.private_health_employer_subsidy)
    p.health_with_sick_pay = a.yes_no(f"{who}Statutory health insurance with Krankengeld", "krankengeld",
                                      p.health_with_sick_pay)
    p.loss_carryforward = a.number(f"{who}Loss carryforward from the last Verlustfeststellungsbescheid in EUR "
                                   "(Verlustvortrag)", "loss", p.loss_carryforward)
    w = p.wage_replacement
    for key, label, hk in (("elterngeld", "Elterngeld received in EUR", "elterngeld"),
                           ("alg1", "Arbeitslosengeld I received in EUR (ALG I)", "alg1"),
                           ("krankengeld", "Krankengeld received in EUR", "krankengeld_amt")):
        if not getattr(w, key):  # a value from the ledger or an earlier answer is kept without asking
            setattr(w, key, a.number(f"{who}{label}", hk, 0))
    c = p.capital
    if not c.income_with_withholding:
        c.income_with_withholding = a.number(f"{who}Capital income per bank certificate in EUR (Kapitalerträge)",
                                             "capital", 0)
        if c.income_with_withholding:
            c.withheld_kest = a.number(f"{who}Kapitalertragsteuer withheld in EUR", "kest", c.withheld_kest)
            c.sparer_used = a.number(f"{who}Sparer-Pauschbetrag already used by the banks in EUR", "sparer",
                                     c.sparer_used)
    if c.income_with_withholding or c.foreign_income:
        c.guenstigerpruefung = a.yes_no(f"{who}Ask for the Günstigerprüfung (personal rate if lower)", "guenstiger",
                                        c.guenstigerpruefung)
    if a.yes_no(f"{who}Freelance or trade income (Selbständigkeit / Gewerbe)", "business", bool(p.businesses)):
        b = p.businesses[0] if p.businesses else Business()
        b = b.model_copy(update={
            "receipts": a.number(f"{who}Business receipts in EUR (Betriebseinnahmen)", "receipts", b.receipts),
            "expenses": a.number(f"{who}Business expenses in EUR (Betriebsausgaben)", "bexpenses", b.expenses),
            "kleinunternehmer": a.yes_no(f"{who}Small-business rule, no VAT charged (Kleinunternehmer)", "klein",
                                         b.kleinunternehmer)})
        p.businesses = [b] + p.businesses[1:]
    if a.yes_no(f"{who}Rental income from a property (Vermietung; only roughly estimated, check it)", "rental",
                bool(p.rentals)):
        r = p.rentals[0] if p.rentals else Rental()
        r = r.model_copy(update={
            "rent_income": a.number(f"{who}Rent received in EUR (Mieteinnahmen)", "rent_income", r.rent_income),
            "allocations": a.number(f"{who}Utility costs paid by the tenant in EUR (Umlagen)", "allocations",
                                    r.allocations),
            "expenses": a.number(f"{who}Costs of the property in EUR (Werbungskosten Vermietung)", "rexpenses",
                                 r.expenses)})
        p.rentals = [r] + p.rentals[1:]
    return p


def run_intake(cfg: Config, year: int, *, inp: Callable[[str], str] | None = None,
               out: Callable[[str], None] = print, path: str | Path | None = None) -> Path:
    """Write ``work/<year>/return.yaml``; an existing file and the ledger supply what is already known."""
    target = Path(path) if path else cfg.work_root / str(year) / "return.yaml"
    existing = load_return(target) if target.exists() else None
    lp = cfg.ledger_path_for(year)
    ledger = Ledger.load(lp) if lp.exists() else Ledger(tax_year=year)
    ret, items = return_from_ledger(ledger, year, profile=load_profile(cfg), base=existing)
    a = _Asker(inp or input, out)
    out(f"Intake for {year}. Blank keeps the value in brackets, ? explains a question.")
    if existing:
        out(f"Found {target}; your earlier answers are the starting point.")

    ret = _set_filing(ret, a.text("Filing: single or joint (Einzel- / Zusammenveranlagung)", "filing", ret.filing,
                                  valid=lambda s: s.lower() in ("single", "joint")).lower())
    ret = ret.model_copy(update={"land": a.text("Bundesland code (e.g. BE, NW, BY)", "land", ret.land,
                                                valid=lambda s: s.upper() in LANDS).upper()})
    ret = ret.model_copy(update={"children": _ask_children(a, ret)})
    if ret.filing == "single" and ret.children:
        ret = ret.model_copy(update={"single_parent": a.yes_no(
            "Single parent, no other adult in the household (Alleinerziehend)", "single_parent", ret.single_parent)})
    ret = ret.model_copy(update={"persons": [_ask_person(a, p, ret) for p in ret.persons]})

    h = ret.household.model_copy()
    for key, label, hk in (("minijob", "Household Minijob labour costs in EUR (Haushaltshilfe)", "minijob"),
                           ("services", "Household services labour costs in EUR (§ 35a)", "services"),
                           ("craftsmen_labour", "Craftsmen labour costs in EUR (Handwerkerleistungen)", "craftsmen")):
        setattr(h, key, a.number(label, hk, getattr(h, key)))
    s = ret.special.model_copy()
    s.donations = a.number("Donations to charities in EUR (Spenden)", "donations", s.donations)
    s.party_donations = a.number("Donations to political parties in EUR (Parteispenden)", "party", s.party_donations)
    if ret.church_members:
        s.church_tax_paid = a.number("Church tax paid directly in EUR (Kirchensteuer, not via wage tax)",
                                     "church_paid", s.church_tax_paid)
    ret = TaxReturn.model_validate(ret.model_copy(update={"household": h, "special": s}).model_dump())

    target.parent.mkdir(parents=True, exist_ok=True)
    dump_return(ret, target)
    out(f"\nWrote {target}")
    if not any(p.employments for p in ret.persons):
        items.append("ask: no wage certificate in the ledger; confirm your Lohnsteuerbescheinigung via "
                     "'steuerkit ingest' or enter it in the return file")
    if items:
        out("\nOpen items:")
        for item in items:
            out(f"  - {item}")
    out("\nNext:")
    for cmd in NEXT:
        out("  " + cmd.format(path=f"work/{year}/return.yaml" if path is None else target))
    return target


def cmd_intake(args: argparse.Namespace) -> int:
    path = Path(args.config)
    if path.exists():
        cfg = load_config(path)
    else:
        print(f"{path} not found; continuing with defaults (work/ under {Path.cwd()}). Run `steuerkit init` in a "
              "checkout of the repository, or pass -c PATH, to use your own settings.")
        cfg = Config(base_dir=Path.cwd())
    year = getattr(args, "year", None) or cfg.tax_year
    cfg = cfg.model_copy(update={"tax_year": year})
    run_intake(cfg, year, path=getattr(args, "out", None))
    return 0


__all__: list[Any] = ["run_intake", "cmd_intake", "HELP"]
