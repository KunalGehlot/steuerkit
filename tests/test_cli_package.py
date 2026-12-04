"""CLI: estimate, package and demo --persona work offline from a return file, without config.yaml."""
import json
import re

import pytest

from steuerkit import cli
from steuerkit.demo.personas import load_persona
from steuerkit.model import dump_return

from test_demo import identifiers_in, offline  # noqa: F401  (offline is a fixture)


def _write(tmp_path, name: str, index: int = 0):
    ret = load_persona(name)[index]
    return ret, dump_return(ret, tmp_path / f"{name}-{ret.year}.yaml")


def test_estimate_prints_and_writes(offline, tmp_path, capsys):  # noqa: F811
    _, path = _write(tmp_path, "single-employee")
    assert cli.main(["estimate", str(path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Income tax estimate 2025 (single assessment)") and "Not tax advice" in out
    target = tmp_path / "x" / "estimate.md"
    assert cli.main(["estimate", str(path), "--out", str(target)]) == 0
    assert target.read_text(encoding="utf-8").startswith("# Income tax estimate 2025")
    assert list(offline.iterdir()) == []


def test_estimate_compare_needs_a_joint_return(offline, tmp_path, capsys):  # noqa: F811
    _, single = _write(tmp_path, "single-employee")
    with pytest.raises(SystemExit) as e:
        cli.main(["estimate", str(single), "--compare"])
    assert "joint" in str(e.value)
    _, joint = _write(tmp_path, "family")
    assert cli.main(["estimate", str(joint), "--compare"]) == 0
    assert "Joint vs. separate assessment" in capsys.readouterr().out
    assert cli.main(["estimate", str(joint)]) == 0
    assert "Joint vs. separate assessment" not in capsys.readouterr().out


def test_estimate_reports_a_missing_or_invalid_file(offline, tmp_path):  # noqa: F811
    with pytest.raises(SystemExit, match="not found"):
        cli.main(["estimate", str(tmp_path / "nope.yaml")])
    bad = tmp_path / "bad.yaml"
    bad.write_text("year: 2025\nfiling: joint\npersons: [{id: A}]\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="not a valid return"):
        cli.main(["package", str(bad)])


def test_package_default_target_and_folder(offline, tmp_path, capsys):  # noqa: F811
    _, path = _write(tmp_path, "single-employee")
    assert cli.main(["package", str(path)]) == 0
    printed = capsys.readouterr().out.split()
    folder = offline / "work" / "2025" / "package" / "elster"
    assert sorted(p.name for p in folder.iterdir()) == ["README.md", "estimate.md", "lines.csv", "lines.json"]
    assert printed == [f"work/2025/package/elster/{n}" for n in ("README.md", "lines.csv", "lines.json",
                                                                 "estimate.md")]
    assert not (offline / "work" / "2025" / "package" / "generic").exists()
    data = json.loads((folder / "lines.json").read_text(encoding="utf-8"))
    assert any((r["form_code"], r["line"], r["kz"], r["value_de"]) == ("N", 5, "110", "52.000,00") for r in data)


def test_package_all_targets(offline, tmp_path, capsys):  # noqa: F811
    _, path = _write(tmp_path, "family")
    out = tmp_path / "pkg"
    assert cli.main(["package", str(path), "--target", "all", "--out", str(out)]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 8 and all(p.startswith(str(out)) for p in printed)
    for rel in ("elster/README.md", "generic/entry-sheet.md", "taxfix/entry-sheet.md"):
        assert (out / rel).is_file()
    assert cli.main(["package", str(path), "--target", "taxfix", "--out", str(tmp_path / "t")]) == 0
    assert [p.name for p in (tmp_path / "t").iterdir()] == ["taxfix"]
    with pytest.raises(SystemExit):
        cli.main(["package", str(path), "--target", "wiso"])
    assert list(offline.iterdir()) == []


def test_demo_persona_writes_packages(offline, tmp_path, capsys):  # noqa: F811
    out = tmp_path / "demo"
    assert cli.main(["demo", "--out", str(out), "--persona", "family", "--persona", "freelance-side-income"]) == 0
    text = capsys.readouterr().out
    assert re.search(r"demo: all \d+ checks passed", text) and "FAIL" not in text
    for name, year in (("family", 2024), ("freelance-side-income", 2025)):
        folder = out / "personas" / name / str(year)
        for rel in ("elster/README.md", "elster/lines.csv", "elster/lines.json", "elster/estimate.md",
                    "generic/entry-sheet.md", "taxfix/entry-sheet.md"):
            assert (folder / rel).is_file(), rel
        assert f"{name} {year}: 8 filing package file(s)" in text
    assert not (out / "personas" / "single-employee").exists()
    packages = [f for f in (out / "personas").rglob("*") if f.is_file() and f.parent.name in
                ("elster", "generic", "taxfix")]
    assert len(packages) == 16
    assert {str(f): identifiers_in(f.read_text(encoding="utf-8")) for f in packages if
            identifiers_in(f.read_text(encoding="utf-8"))} == {}
    assert list(offline.iterdir()) == []


def test_demo_rejects_an_unknown_persona(offline, tmp_path):  # noqa: F811
    with pytest.raises(SystemExit, match="unknown persona"):
        cli.main(["demo", "--out", str(tmp_path / "d"), "--persona", "nobody"])


def test_package_refuses_an_identifier_in_a_text_field_without_traceback(tmp_path, capsys):
    import yaml

    from steuerkit import cli

    ret = {"year": 2024, "persons": [{"id": "A", "employments": [
        {"employer": "Muster GmbH DE89 3704 0044 0532 0130 00", "gross_wage": 30000}]}]}
    path = tmp_path / "return.yaml"
    path.write_text(yaml.safe_dump(ret), encoding="utf-8")
    assert cli.main(["package", str(path), "--out", str(tmp_path / "pkg")]) == 1
    err = capsys.readouterr().err
    assert "nothing written" in err and "employer" in err
    assert not (tmp_path / "pkg").exists() or not any((tmp_path / "pkg").rglob("*.md"))
