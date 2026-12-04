"""Persona demos: the fixtures validate, stay consistent with each other, and every self-check passes."""
import re
from importlib import resources

import pytest
import yaml

from steuerkit.demo import run_demo
from steuerkit.demo.personas import PERSONAS, load_persona, run_personas
from steuerkit.estimate import estimate
from steuerkit.model import TaxReturn

from test_demo import identifiers_in, offline  # noqa: F401  (offline is a fixture)


def test_every_persona_file_validates():
    root = resources.files("steuerkit.demo").joinpath("fixtures", "personas")
    files = [f for f in root.iterdir() if f.name.endswith(".yaml")]
    assert len(files) == 5
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert text.startswith("# Persona (fictional)")
        TaxReturn.model_validate(yaml.safe_load(text))
    assert all(load_persona(n) for n in PERSONAS)
    with pytest.raises(ValueError):
        load_persona("nobody")


def test_all_self_checks_pass(tmp_path):
    lines: list[str] = []
    results = run_personas(tmp_path / "p", out=lines.append)
    assert len(results) >= 15
    assert [r for r in results if not r[1]] == []
    text = "\n".join(lines)
    assert "single-employee" in text and "student-second-degree" in text
    for name, years in (("single-employee", [2025]), ("family", [2024]), ("freelance-side-income", [2025]),
                        ("student-second-degree", [2023, 2024])):
        for y in years:
            assert (tmp_path / "p" / name / str(y) / "return.yaml").is_file()
            md = (tmp_path / "p" / name / str(y) / "estimate.md").read_text(encoding="utf-8")
            assert md.rstrip().endswith("binding.") and "Not tax advice" in md
    assert "Joint vs. separate assessment" in (tmp_path / "p" / "family" / "2024" / "estimate.md").read_text()


def test_student_files_stay_consistent():
    r23, r24 = load_persona("student-second-degree")
    assert (r23.year, r24.year) == (2023, 2024)
    loss = estimate(r23).loss_carryforward
    assert loss > 0 and r24.persons[0].loss_carryforward == loss


def test_a_broken_expectation_is_reported(tmp_path, monkeypatch):
    import steuerkit.demo.personas as mod
    real = mod.load_persona

    def broken(name):
        rets = real(name)
        if name == "single-employee":
            rets[0].persons[0].work_expenses.commute_days = 0
            rets[0].persons[0].work_expenses.work_equipment = 0
            rets[0].persons[0].work_expenses.union_fees = 0
            rets[0].persons[0].work_expenses.homeoffice_days = 0
        return rets
    monkeypatch.setattr(mod, "load_persona", broken)
    res = run_personas(tmp_path / "p", ["single-employee"], out=lambda _: None)
    assert any(not ok and "beat the Pauschbetrag" in n for n, ok, _ in res)


def test_run_demo_with_personas_offline(offline, tmp_path):  # noqa: F811
    lines: list[str] = []
    out = tmp_path / "demo"
    assert run_demo(out, out=lines.append, personas=["family", "freelance-side-income"], parts={"personas"}) == 0
    text = "\n".join(lines)
    assert re.search(r"demo: all \d+ checks passed", text) and "FAIL" not in text
    assert (out / "personas" / "family" / "2024" / "estimate.md").is_file()
    assert not (out / "personas" / "single-employee").exists() and not (out / "work").exists()
    assert identifiers_in(text) == set()
    assert list(offline.iterdir()) == []
    assert run_demo(tmp_path / "x", out=lambda _: None, parts={"bogus"}) == 2


def test_default_demo_includes_personas(offline, tmp_path):  # noqa: F811
    lines: list[str] = []
    assert run_demo(tmp_path / "d", out=lines.append) == 0
    assert "== 4. personas" in "\n".join(lines)
    assert (tmp_path / "d" / "personas" / "student-second-degree" / "2024" / "estimate.md").is_file()


def test_render_packages_hook_is_called_once_per_return(tmp_path):
    calls = []

    def hook(ret, folder):
        calls.append((ret.year, folder.parent.name))
        f = folder / "package.txt"
        f.write_text("x")
        return [f]

    lines: list[str] = []
    res = run_personas(tmp_path / "p", out=lines.append, render_packages=hook)
    assert all(ok for _, ok, _ in res)
    assert sorted(calls) == [(2023, "student-second-degree"), (2024, "family"), (2024, "student-second-degree"),
                             (2025, "freelance-side-income"), (2025, "single-employee")]
    assert sum("package.txt" in ln for ln in lines) == 5
