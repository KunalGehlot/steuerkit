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
