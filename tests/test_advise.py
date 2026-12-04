"""Advisor: profile dates, intake, statement signals, critical checks, and the analyse → ask → re-analyse loop."""
from datetime import date
from pathlib import Path

from fakes import FakeStructuredLLM

from steuerkit.advise.advisor import parse_answer, run_advise
from steuerkit.advise.profile import Degree, Job, Profile, load_profile, run_intake, year_rows
from steuerkit.advise.signals import analyse, detect, employment_months, reimbursement_pairs
from steuerkit.config import Config
from steuerkit.ingest.statements import load_tabular
from steuerkit.ledger import Fact, Ledger, Source

TODAY = date(2026, 11, 22)

# Synthetic history: arrived March 2022 for a master's in environmental engineering, a paid internship in 2023,
# full-time job from July 2024; first degree in Brazil (a home country without a preset).
STATEMENT = """Buchungstag;Empfänger;Verwendungszweck;Betrag
25.03.2022;Expatrio Global Services GmbH;Auszahlung Sperrkonto 03/2022;934,00
25.04.2022;Expatrio Global Services GmbH;Auszahlung Sperrkonto 04/2022;934,00
04.04.2022;Beispiel Universität;Semesterbeitrag SoSe 2022;-298,40
11.04.2022;Beispiel Universität Weiterbildung;Studiengebühr Master Rate 1;-6.500,00
02.05.2022;VHS Musterstadt;Deutschkurs B1;-260,00
01.05.2022;AOK;Beitrag Studenten;-118,00
16.06.2022;Wise Europe;From Erika Mustermann (family support);1.500,00
31.05.2023;Beispiel Labor GmbH;Praktikumsvergütung Mai;1.120,00
30.06.2023;Beispiel Labor GmbH;Praktikumsvergütung Juni;1.120,00
14.07.2023;Deutsche Bahn;Bahnticket Vorstellungsgespräch;-64,50
03.08.2023;Beispiel Labor GmbH;Reisekosten Erstattung zur Gehaltsabrechnung 07/2023;64,50
28.12.2023;notebooksbilliger.de;Rechnung 8812 Laptop;-1.149,00
31.07.2024;Musterfirma AG;Gehalt Juli;4.100,00
30.08.2024;Musterfirma AG;Gehalt August;4.100,00
06.01.2025;Wise Europe;To Erika Mustermann parents support;-250,00
05.02.2025;Wise Europe;To Erika Mustermann parents support;-250,00
"""


def profile() -> Profile:
    return Profile(
        arrived_in_germany="2022-03-21", home_country="Brazil",
        first_degree=Degree(name="BSc Chemistry", country="Brazil", end="2021-07", completed=True),
        german_study=Degree(name="MSc Environmental Engineering", institution="Beispiel Universität",
                            country="Germany", start="2022-04", end="2024-09", full_time=True),
        jobs=[Job(employer="Beispiel Labor GmbH", type="internship", start="2023-05", end="2023-10"),
              Job(employer="Musterfirma AG", type="fulltime", start="2024-07")],
        jobs_complete=True, prior_returns={"2022": "none", "2023": "none", "2024": "none", "2025": "none"},
        flags={"blocked_account_provider": "Expatrio", "supports_relatives": True,
               "foreign_income_arrival_year": True, "foreign_accounts": None, "scholarship": False,
               "unemployment_benefit": False, "study_loan": None, "moved_for_job": True})


def txns(tmp_path: Path):
    p = tmp_path / "input/2023/statements/bank.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(STATEMENT, encoding="utf-8")
    return load_tabular(p, file="input/2023/statements/bank.csv", file_idx=1, llm=None)


# ----------------------------------------------------------------------------- profile & deadlines
def test_profile_years_and_deadlines():
    prof = profile()
    assert prof.scope_years(2025, TODAY) == [2022, 2023, 2024, 2025]
    assert prof.residency(2022) == "partial (from 2022-03-21)" and prof.residency(2023) == "full"
    assert prof.studying(2022) and prof.studying(2024) and not prof.studying(2025) and prof.second_degree() is True
    assert [j.employer for j in prof.jobs_in(2025)] == ["Musterfirma AG"]
    assert "second degree" in prof.context_for_year(2023) and "Beispiel Labor GmbH" in prof.context_for_year(2023)

    earlier = profile()
    earlier.arrived_in_germany = "2021-08-01"
    earlier.prior_returns = {"2021": "none", "2022": "none"}
    rows = {r.year: r for r in year_rows(earlier, earlier.scope_years(2025, TODAY), TODAY)}
    assert list(rows) == [2021, 2022, 2023, 2024, 2025]
    assert rows[2022].voluntary_deadline == date(2026, 12, 31) and rows[2022].urgent  # 39 days left
    assert not rows[2021].voluntary_open and rows[2021].loss_open                  # refund gone, loss until 2028
    assert "Verlustfeststellung" in rows[2021].note and "31.12.2028" in rows[2021].note
    assert not rows[2025].urgent

    assessed = profile()
    assessed.prior_returns["2024"] = "assessed"
    r24 = next(r for r in year_rows(assessed, [2024], TODAY))
    assert "Einspruch" in r24.note


def test_intake_asks_only_whats_missing(tmp_path):
    prof = Profile()
    answers = iter([
        "2022-03-21", "Brazil",
        "BSc Chemistry; Brazil; 2021-07", "y",
        "MSc Environmental Engineering; Beispiel Universität; 2022-04; 2024-09", "y",
        "Beispiel Labor GmbH; internship; DE; 2023-05; 2023-10", "Musterfirma AG; fulltime; DE; 2024-07;", "",
        "none", "filed", "none", "assessed",             # 2022, 2023, 2024, 2025
        "y", "n", "y", "n", "n", "y", "y",               # flags
        "Expatrio",
    ])
    run_intake(prof, lambda: prof.scope_years(2025, TODAY), inp=lambda _: next(answers), out=lambda s: None)
    assert prof.arrived_in_germany == "2022-03-21" and prof.home_country == "Brazil"
    assert prof.first_degree.completed is True and prof.first_degree.country == "Brazil"
    assert prof.german_study.institution == "Beispiel Universität" and prof.german_study.full_time is True
    assert [j.type for j in prof.jobs] == ["internship", "fulltime"] and prof.jobs[1].end is None
    assert prof.prior_returns == {"2022": "none", "2023": "filed", "2024": "none", "2025": "assessed"}
    assert prof.flags["foreign_income_arrival_year"] is True and prof.flags["supports_relatives"] is True
    assert prof.flags["blocked_account_provider"] == "Expatrio"
    # second run: nothing left to ask
    run_intake(prof, lambda: prof.scope_years(2025, TODAY), inp=lambda _: (_ for _ in ()).throw(AssertionError),
               out=lambda s: None)


def test_config_profile_overrides_stored(tmp_path):
    cfg = Config(base_dir=tmp_path, profile={"arrived_in_germany": "2022-03-21", "home_country": "Brazil"})
    prof = load_profile(cfg)
    assert prof.arrived_in_germany == "2022-03-21" and prof.home_country == "Brazil"


# ----------------------------------------------------------------------------- signals
def test_signals_classify_money_flows(tmp_path):
    ts = txns(tmp_path)
    hits = detect(ts)
    ids = {(h.rule.id, h.txn.ref) for h in hits}
    by_rule = lambda rid: {ref for r, ref in ids if r == rid}  # noqa: E731
    assert len(by_rule("blocked_account")) == 2
    assert len(by_rule("university")) == 2                         # tuition + Semesterbeitrag
    assert len(by_rule("language_course")) == 1
    assert len(by_rule("transfer_abroad_in")) == 1 and len(by_rule("transfer_abroad_out")) == 2
    assert len(by_rule("health_insurance")) == 1
    # blocked-account payouts and family money are never mistaken for salary
    assert not any(h.rule.id == "salary" and "Expatrio" in h.txn.counterparty for h in hits)
    assert not any(h.rule.id == "salary" and "Wise" in h.txn.counterparty for h in hits)
    months = employment_months(hits)
    assert months[2023] == {"beispiel labor": [5, 6]}               # the refund in August is not pay
    assert list(months[2024].values()) == [[7, 8]]
    pairs = reimbursement_pairs(ts)
    assert len(pairs) == 1 and pairs[0][1].purpose.startswith("Bahnticket")


def test_year_boundary_and_analysis(tmp_path):
    led = Ledger(tax_year=2024)
    led.add(Fact(id="D001", field="work_equipment", label="Laptop", value=1149.0, unit="EUR", date="2023-12-20",
                 status="proposed", linked=["S001"], sources=[Source(file="laptop.pdf")]))
    led.add(Fact(id="S001", field="work_equipment", label="Laptop", value=1149.0, unit="EUR", date="2023-12-28",
                 origin="statement", status="merged", sources=[Source(file="bank.csv")]))
    a = analyse(txns(tmp_path), [2022, 2023, 2024, 2025], {2024: led})
    assert any("2024/D001" in b and "§11" in b for b in a.boundary)
    assert {s.rule_id for s in a.summaries if s.year == 2022} >= {"blocked_account", "university", "language_course"}
    assert any("beispiel universit" in line for line in a.counterparties[2022])


# ----------------------------------------------------------------------------- advise loop
def test_advise_round_trip_writes_answers_where_they_belong(tmp_path):
    cfg = Config(base_dir=tmp_path)
    from steuerkit.advise.profile import save_profile
    save_profile(cfg, profile())
    contexts = []

    def advise_handler(content):
        ctx = content[0]["text"]
        contexts.append(ctx)
        if len(contexts) == 1:
            assert "| 2022 | partial (from 2022-03-21) | yes |" in ctx
            assert "blocked_account" in ctx and "university" in ctx and "language_course" in ctx
            assert "2023: beispiel labor: months [5, 6]" in ctx
            assert "possible reimbursement" in ctx
            assert "preset facts" not in ctx                         # Brazil has no country preset
            return {
                "summary": "Master's costs 2022–2024 can be carried into the salary years.",
                "year_plan": [{"year": 2022, "recommendation": "file_for_loss_determination",
                               "reason": "master's costs", "priority": 1},
                              {"year": 2024, "recommendation": "file_return", "reason": "salary + loss", "priority": 1}],
                "opportunities": [{"title": "Master's tuition as study costs", "rule_id": "SECOND_DEGREE",
                                   "years": [2022], "mechanism": "tuition 2022 → loss → offsets 2024 salary",
                                   "evidence": ["s1:r4", "s1:r5"], "est_amount_eur": 6798.40, "status": "needs_info",
                                   "next_step": "confirm total tuition paid in 2022"}],
                "obligations": [{"title": "Foreign income before arrival", "rule_id": "ARRIVAL_YEAR",
                                 "years": [2022], "why": "Progressionsvorbehalt", "next_step": "declare it"}],
                "challenges": [{"target": "s1:r6", "issue": "German course", "rule_id": "GERMAN_COURSE",
                                "fix": "don't claim"},
                               {"target": "s1:r11", "issue": "interview ticket was reimbursed", "rule_id": "REIMBURSED",
                                "fix": "don't claim"}],
                "questions": [
                    {"id": "tuition_total_2022", "year": 2022, "rule_id": "SECOND_DEGREE",
                     "question": "Total master's tuition you paid in 2022 (EUR)?", "why": "size of the 2022 loss",
                     "answer_type": "number_eur", "target": "ledger", "field": "study_tuition",
                     "category": "study_costs", "priority": 1},
                    {"id": "campus_days_2023", "year": 2023, "rule_id": "UNI_COMMUTE",
                     "question": "Days on campus in 2023?", "why": "commute allowance", "answer_type": "number",
                     "target": "ledger", "field": "study_travel", "priority": 2},
                    {"id": "flag_parents_needy", "year": None, "rule_id": "FOREIGN_SUPPORT",
                     "question": "Do your parents have little income and assets of their own?",
                     "why": "§33a requires neediness", "answer_type": "yes_no", "target": "profile", "priority": 1},
                    {"id": "prior_return_2023", "year": None, "rule_id": "LOSS_DEADLINE",
                     "question": "Status of your 2023 return?", "why": "Bescheid blocks loss", "answer_type": "choice",
                     "options": ["none", "filed", "assessed"], "target": "profile", "priority": 1},
                    {"id": "tuition_total_2022", "year": 2022, "rule_id": "SECOND_DEGREE", "question": "dup",
                     "why": "x", "answer_type": "number_eur", "target": "ledger", "priority": 1},
                    {"id": "out_of_scope", "year": 2019, "rule_id": "X", "question": "Old year?", "why": "x",
                     "answer_type": "weird", "target": "profile", "priority": 3},
                ]}
        # round 2 sees the answers and must not be asked them again
        assert "[tuition_total_2022]" in ctx and "-> 6500.0" in ctx
        assert "2022/U001" in ctx
        return {"summary": "Updated.", "year_plan": [], "opportunities": [], "obligations": [], "challenges": [],
                "questions": [{"id": "tuition_total_2022", "year": 2022, "rule_id": "SECOND_DEGREE",
                               "question": "Total master's tuition you paid in 2022 (EUR)?", "why": "x",
                               "answer_type": "number_eur", "target": "ledger", "priority": 1}]}

    answers = iter([        # order = priority, then year (profile questions first)
        "y",                # parents needy
        "1",                # prior return 2023 -> none
        "?", "6.500,00",    # tuition: ask why first, then answer (German format)
        "",                 # campus days: skip
        "",                 # out-of-scope question (year cleared, type -> text): skip
    ])
    llm = FakeStructuredLLM({"record_advice": advise_handler})
    logs = []
    advice = run_advise(cfg, llm, rounds=2, ask=True, inp=lambda _: next(answers), out=logs.append, today=TODAY,
                        txns=txns(tmp_path))

    assert len(contexts) == 2 and advice["questions"] == []        # repeat question filtered in round 2
    assert any("why: size of the 2022 loss" in line for line in logs)
    led22 = Ledger.load(cfg.ledger_path_for(2022))
    f = led22.facts[0]
    assert (f.id, f.field, f.value, f.unit, f.status, f.origin) == ("U001", "study_tuition", 6500.0, "EUR",
                                                                   "confirmed", "user")
    assert not cfg.ledger_path_for(2023).exists()                   # skipped answer creates nothing
    prof = load_profile(cfg)
    assert prof.flags["parents_needy"] is True and prof.prior_returns["2023"] == "none"
    assert {a["id"] for a in prof.answers} == {"tuition_total_2022", "flag_parents_needy", "prior_return_2023"}
    md = (tmp_path / "work/advice.md").read_text()
    assert "analysis round 2" in md and (tmp_path / "work/advice.json").exists()
    assert md.startswith("# Year plan and findings — ") and "> Not tax advice: a tool's analysis" in md.splitlines()[2]


def test_advise_report_lists_years_rules_and_next_commands(tmp_path):
    cfg = Config(base_dir=tmp_path)
    from steuerkit.advise.profile import save_profile
    save_profile(cfg, profile())

    def handler(content):
        return {"summary": "s", "year_plan": [{"year": 2022, "recommendation": "file_for_loss_determination",
                                              "reason": "master's", "priority": 1}],
                "opportunities": [{"title": "Master's tuition", "rule_id": "SECOND_DEGREE", "years": [2022],
                                   "mechanism": "m", "evidence": ["s1:r5"], "est_amount_eur": 6500,
                                   "status": "ready", "next_step": "n"},
                                  {"title": "Made-up rule", "rule_id": "NOPE", "years": [2022], "mechanism": "m",
                                   "evidence": [], "status": "unlikely", "next_step": "n"}],
                "obligations": [], "challenges": [], "questions": []}

    run_advise(cfg, FakeStructuredLLM({"record_advice": handler}), ask=False, out=lambda s: None, today=TODAY,
               txns=txns(tmp_path))
    md = (tmp_path / "work/advice.md").read_text()
    assert "| 2022 | partial (from 2022-03-21) | yes | none |" in md
    assert "**file to record the loss**" in md
    assert "6,500.00" in md
    assert "SECOND_DEGREE** Master's after a completed first degree" in md and "BFH VI R 17/20" in md
    assert "rule not in rulebook — verify" in md
    assert "python -m steuerkit --year 2022 ingest" in md


def test_parse_answer_types():
    assert parse_answer("ja", {"answer_type": "yes_no"}) == (True, None)
    assert parse_answer("1.234,50", {"answer_type": "number_eur"}) == (1234.5, None)
    assert parse_answer("14.03.2024", {"answer_type": "date"}) == ("2024-03-14", None)
    assert parse_answer("2", {"answer_type": "choice", "options": ["none", "filed"]}) == ("filed", None)
    assert parse_answer("ass", {"answer_type": "choice", "options": ["none", "assessed"]}) == ("assessed", None)
    assert parse_answer("abc", {"answer_type": "number"})[1]


def test_ingest_classification_uses_profile_context(tmp_path):
    from steuerkit.advise.profile import save_profile
    from steuerkit.ingest.pipeline import run_ingest

    cfg = Config(base_dir=tmp_path, tax_year=2023)
    save_profile(cfg, profile())
    txns(tmp_path)  # writes the statement file
    (tmp_path / "input/2023/documents").mkdir(parents=True, exist_ok=True)
    llm = FakeStructuredLLM({"record_candidates": lambda c: {"candidates": []}})
    run_ingest(cfg, llm, log=lambda s: None)
    system = llm.systems[0]
    assert "second degree" in system and "Expatrio" in system and "Sperrkonto" in system
    assert cfg.ledger_path == tmp_path / "work/2023/ledger.json" and cfg.ledger_path.exists()


def test_reimbursement_is_not_counted_as_salary(tmp_path):
    from steuerkit.advise.signals import summarize
    sal = [s for s in summarize(detect(txns(tmp_path))) if s.rule_id == "salary" and s.year == 2023]
    assert sal[0].n == 2 and sal[0].total == 2240.0                # the refund mentions "Gehalt" but is no pay
