"""`init` outside a checkout, and the rulebook entries the signals point at."""
from steuerkit import cli
from steuerkit.advise.knowledge import RULE_IDS, rule
from steuerkit.advise.signals import SIGNAL_RULES


def test_init_without_example_file_says_so_and_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "EXAMPLE", tmp_path / "missing.yaml")
    target = tmp_path / "config.yaml"
    assert cli.main(["-c", str(target), "init"]) == 1
    assert "copy config.example.yaml from the repository" in capsys.readouterr().err
    assert not target.exists()


def test_every_signal_points_at_a_rule_and_medical_has_its_own():
    assert {r.rule_ref for r in SIGNAL_RULES} <= RULE_IDS
    medical = next(r for r in SIGNAL_RULES if r.id == "medical")
    assert medical.rule_ref == "MEDICAL_COSTS"
    m = rule("MEDICAL_COSTS")
    assert m.kind == "saving" and m.certainty == "settled" and m.basis == "§33 EStG"
    assert m.source == "https://www.gesetze-im-internet.de/estg/__33.html"


def test_rulebook_text_has_no_date_bound_wording():
    from steuerkit.advise.knowledge import rulebook_text
    text = rulebook_text()
    assert "currently 2022" not in text and "closes 31.12" not in text and "carries losses forward automatically" not in text


def test_knowledge_source_has_no_hardcoded_euro_figures():
    """Statutory figures come from steuerkit.law: no 4+ digit euro amount in the rule texts (ids, URLs, § ok)."""
    import re
    from pathlib import Path

    from steuerkit.advise import knowledge
    src = Path(knowledge.__file__).read_text(encoding="utf-8")
    src = re.sub(r"https?://\S+", "", src)
    src = re.sub(r"§+\s?\d+[a-z]?|\bBFH [A-Z ]+\d+/\d+|\b(?:19|20)\d\d\b", "", src)  # § refs, case numbers, years
    hits = re.findall(r"€\s?\d[\d.,]{3,}|\d[\d.,]{3,}\s?(?:€|EUR|Euro)", src)
    assert not hits, hits
    assert not re.search(r"€\s?\d", src)  # not even small euro amounts: the {placeholders} carry them


def test_rule_figures_are_rendered_from_law():
    from steuerkit import law
    from steuerkit.advise.knowledge import rule
    text = rule("WERKSTUDENT_REFUND").mechanism
    assert f"{law.value('grundfreibetrag', 2025):,.0f}" in text
    assert "{" not in text and "{" not in rule("WORK_EXPENSES").mechanism


def test_loss_rules_state_the_carry_back_and_the_181_limit():
    second = rule("SECOND_DEGREE").mechanism
    assert "first carried back" in second and "insgesamt" in second
    assert "vorrangig vor Sonderausgaben, außergewöhnlichen Belastungen und sonstigen Abzugsbeträgen" in second
    assert "Any excess becomes a loss carryforward" not in second
    deadline = rule("LOSS_DEADLINE")
    assert "pflichtwidrig unterlassen hat" in deadline.mechanism and "Satz 6" in deadline.basis


def test_foreign_capital_rule_points_at_anlage_kap_and_32d():
    r = rule("FOREIGN_CAPITAL")
    assert "§34c" not in r.basis and "§32d Abs. 3 and 5" in r.basis
    assert "Anlage KAP" in r.mechanism


def test_tax_help_signal_does_not_promise_a_deduction():
    note = next(r for r in SIGNAL_RULES if r.id == "tax_help").meaning
    assert note.startswith("Tax software/advice: may be deductible") and note.endswith("check.")
