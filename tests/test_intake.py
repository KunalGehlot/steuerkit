"""Guided intake: scripted answers -> a valid return.yaml, re-runs keep answers, '?' explains, no identifiers asked."""
from __future__ import annotations

from steuerkit.config import Config
from steuerkit.intake import cmd_intake, run_intake
from steuerkit.ledger import Fact, Ledger, Source
from steuerkit.model import load_return

FORBIDDEN = ("steuer-id", "steuerid", "iban", "steuernummer", "geburtsdatum", "date of birth", "address", "name:")


class Script:
    """Feeds answers in order and records every prompt; unanswered prompts get a blank (keep)."""

    def __init__(self, answers: list[str]):
        self.answers, self.prompts, self.out = list(answers), [], []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.answers.pop(0) if self.answers else ""

    def say(self, text: str) -> None:
        self.out.append(text)


def cfg_for(tmp_path) -> Config:
    return Config(tax_year=2025, base_dir=tmp_path)


def test_scripted_answers_write_a_valid_return(tmp_path):
    cfg = cfg_for(tmp_path)
    s = Script(["single", "be", "1", "2021", "12", "n", "1800", "0",   # filing, land, one child
                "n",                                                   # single parent
                "y", "0", "0", "y", "y", "0",                          # church, GdB, Pflegegrad, car, Krankengeld, loss
                "0", "0", "0",                                         # Elterngeld, ALG I, Krankengeld received
                "1200", "250", "800", "y",                             # capital, KESt, Sparer used, Günstigerprüfung
                "n", "n",                                              # business, rental
                "0", "500", "300", "120", "0", "40"])                  # Minijob, services, craftsmen, donations, party, church tax
    path = run_intake(cfg, 2025, inp=s, out=s.say)
    assert path == tmp_path / "work/2025/return.yaml"
    ret = load_return(path)
    assert (ret.land, ret.filing, ret.persons[0].church_member) == ("BE", "single", True)
    assert ret.children[0].birth_year == 2021 and ret.children[0].childcare_costs == 1800
    c = ret.persons[0].capital
    assert (c.income_with_withholding, c.withheld_kest, c.sparer_used, c.guenstigerpruefung) == (1200, 250, 800, True)
    assert (ret.household.services, ret.household.craftsmen_labour, ret.special.donations) == (500, 300, 120)
    assert ret.special.church_tax_paid == 40
    text = "\n".join(s.out)
    assert "steuerkit estimate work/2025/return.yaml" in text
    assert "steuerkit package work/2025/return.yaml --target elster" in text


def test_rerun_keeps_previous_answers(tmp_path):
    cfg = cfg_for(tmp_path)
    s1 = Script(["joint", "NW", "0"])
    p = run_intake(cfg, 2025, inp=s1, out=s1.say)
    first = load_return(p)
    assert first.filing == "joint" and len(first.persons) == 2
    s2 = Script([])  # all blank: keep everything
    run_intake(cfg, 2025, inp=s2, out=lambda _: None)
    again = load_return(p)
    assert again.model_dump() == first.model_dump()


def test_question_mark_explains_and_asks_again(tmp_path):
    s = Script(["?", "single", "?", "by"])
    run_intake(cfg_for(tmp_path), 2025, inp=s, out=s.say)
    assert any("Einzelveranlagung" in o for o in s.out)
    assert any("federal state" in o for o in s.out)
    assert s.prompts[0] == s.prompts[1]  # the same question again after the help


def test_invalid_answers_are_rejected_not_stored(tmp_path):
    s = Script(["maybe", "single", "ZZ", "BE"])
    path = run_intake(cfg_for(tmp_path), 2025, inp=s, out=s.say)
    assert load_return(path).land == "BE"


def test_no_prompt_asks_for_identifiers(tmp_path):
    s = Script(["joint", "BE", "2", "2020", "12", "n", "0", "0", "2022", "12", "n", "0", "0", "y"] + ["y"] * 40)
    run_intake(cfg_for(tmp_path), 2025, inp=s, out=s.say)
    assert s.prompts
    for prompt in s.prompts:
        assert not any(w in prompt.lower() for w in FORBIDDEN), prompt


def test_ledger_values_are_used_and_not_asked_again(tmp_path):
    cfg = cfg_for(tmp_path)
    led = Ledger(tax_year=2025, facts=[
        Fact(id="D1", field="parental_allowance", value=4000, unit="EUR", status="confirmed"),
        Fact(id="D2", field="gross_wage", value=30000, unit="EUR", status="confirmed", sources=[Source(file="a.pdf")]),
        Fact(id="D3", field="support_relatives_abroad", value=1000, unit="EUR", status="confirmed")])
    led.save(cfg.ledger_path_for(2025))
    s = Script([])
    path = run_intake(cfg, 2025, inp=s, out=s.say)
    ret = load_return(path)
    assert ret.persons[0].wage_replacement.elterngeld == 4000 and ret.persons[0].employments[0].gross_wage == 30000
    assert not any("Elterngeld" in p for p in s.prompts)
    assert any("D3" in o for o in s.out)  # the open item names the fact


def test_cmd_intake_uses_config_and_out(tmp_path, monkeypatch):
    import argparse

    import steuerkit.intake as mod
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("tax_year: 2025\n", encoding="utf-8")
    monkeypatch.setattr("builtins.input", lambda _="": "")
    target = tmp_path / "x" / "r.yaml"
    assert mod.cmd_intake(argparse.Namespace(config=str(cfg_path), year=2025, out=str(target))) == 0
    assert load_return(target).year == 2025
    assert cmd_intake  # exported


def test_intake_without_config_uses_defaults(tmp_path, monkeypatch, capsys):
    import argparse
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    args = argparse.Namespace(config="config.yaml", year=2025, out=None)
    assert cmd_intake(args) == 0
    assert "not found; continuing with defaults" in capsys.readouterr().out
    assert (tmp_path / "work/2025/return.yaml").exists()


def test_intake_help_minijob_has_no_transfer_rule_and_new_questions():
    from steuerkit.intake import HELP
    assert "not to the Minijob" in HELP["minijob"]
    assert "Nr. 24" in HELP["employer_subsidy"]


def test_intake_asks_marks_only_with_disability_and_subsidy_only_with_private_health(tmp_path):
    from steuerkit.model import Employment
    cfg = cfg_for(tmp_path)
    s = Script(["single", "be", "0", "y", "50", "G, aG"])
    run_intake(cfg, 2025, inp=s, out=s.say)
    assert any("Merkzeichen" in p for p in s.prompts)
    assert not any("employer subsidy" in p for p in s.prompts)
    assert not any(w in p.lower() for p in s.prompts for w in FORBIDDEN)
    ret = load_return(tmp_path / "work/2025/return.yaml")
    assert ret.persons[0].disability_marks == ["G", "aG"]
    # private health + an employment: the subsidy is asked, stored per employment
    ret.persons[0].private_health = 2000
    ret.persons[0].employments = [Employment()]
    from steuerkit.model import dump_return
    dump_return(ret, tmp_path / "work/2025/return.yaml")
    prompts = []

    def inp(prompt):
        prompts.append(prompt)
        return "1.200,50" if "employer subsidy" in prompt else ""
    run_intake(cfg, 2025, inp=inp, out=lambda _: None)
    assert any("employer subsidy" in p for p in prompts)
    assert load_return(tmp_path / "work/2025/return.yaml").persons[0].employments[0].private_health_employer_subsidy == 1200.5
