"""The offline demo: runs end to end, matches every expected outcome, touches no model, phone, network or config."""
import json
import re
import socket
import subprocess
import sys

import pytest

import steuerkit.config
import steuerkit.llm
from steuerkit import cli
from steuerkit.config import DEFAULT_SENSITIVE_VALUE_PATTERNS
from steuerkit.demo import MARKER, run_demo
from steuerkit.demo.canned import CANNED_LABEL, CannedAnalysis, fixture_text
from steuerkit.demo.taxfix_phone import FAKE_IBAN

# The only identifier-shaped values the demo may contain: synthetic placeholders that belong to nobody.
PLACEHOLDERS = {FAKE_IBAN}


def _unanchored(pattern: str) -> re.Pattern[str]:
    """A default sensitive-value pattern (anchored, for one typed value) turned into a search over free text."""
    core = pattern.removeprefix("^").removesuffix("$")
    if core == "@":
        return re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
    return re.compile(rf"(?<![\w/.,-]){core}(?!\w|[/.,-]\w)")


IDENTIFIERS = [_unanchored(p) for p in DEFAULT_SENSITIVE_VALUE_PATTERNS]


def identifiers_in(text: str) -> set[str]:
    """IBANs, Steuer-IDs, Steuernummern, ELSTER numbers and e-mail addresses in `text`."""
    return {m.group(0).strip() for rx in IDENTIFIERS for m in rx.finditer(text)}


def boom(*a, **k):
    raise AssertionError("the demo touched something it must not")


@pytest.fixture
def offline(tmp_path, monkeypatch):
    """cwd = an empty folder; subprocess, model backends, the Anthropic client, the config loader and sockets raise."""
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(steuerkit.llm.LLM, "__init__", boom)
    monkeypatch.setattr(steuerkit.llm.ClaudeCodeLLM, "__init__", boom)
    monkeypatch.setattr(steuerkit.llm, "make_llm", boom)
    monkeypatch.setattr(steuerkit.config, "load_config", boom)
    monkeypatch.setattr(cli, "load_config", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setitem(sys.modules, "anthropic", None)  # `import anthropic` now raises ImportError
    return work


def test_demo_runs_offline_and_every_check_passes(offline, tmp_path):
    lines: list[str] = []
    out = tmp_path / "demo"
    assert run_demo(out, out=lines.append) == 0
    text = "\n".join(lines)
    assert re.search(r"demo: all \d+ checks passed", text) and "FAIL" not in text and "MISMATCH" not in text
    advice = (out / "work" / "advice.md").read_text(encoding="utf-8")
    assert CANNED_LABEL in advice and "## Years" in advice and "| 2022 |" in advice and "**URGENT**" in advice
    assert (out / "work" / "2023" / "review.md").is_file() and (out / MARKER).is_file()
    assert (out / "input" / "2022" / "statements" / "bank.csv").is_file()
    assert "REFUSED" in text and "ALLOWED" in text and "2022: blocked_account 3" in text
    assert re.search(r"alert dismiss Abbrechen +ALLOWED +ALLOWED .* OK", text)
    assert re.search(r"alert dismiss \(plain.* +REFUSED +REFUSED .* OK", text)
    assert re.search(r"stale: tapt Weiter; tapt Weiter +REFUSED +REFUSED .* OK", text)
    assert list(offline.iterdir()) == []  # nothing written outside the output folder


def test_plan_outcome_in_the_files(offline, tmp_path):
    out = tmp_path / "demo"
    assert run_demo(out, out=lambda _: None) == 0
    ledger = json.loads((out / "work" / "2023" / "ledger.json").read_text(encoding="utf-8"))
    status = {f["id"]: f["status"] for f in ledger["facts"]}
    assert {i for i, s in status.items() if s == "confirmed"} == {"D001", "D002", "D004", "D005"}
    assert {i for i, s in status.items() if s == "rejected"} == {"D003", "S001"}
    assert status["D006"] == "proposed"  # the row with the wrong value was not applied


def test_rerun_into_the_same_folder(offline, tmp_path):
    out = tmp_path / "demo"
    assert run_demo(out, out=lambda _: None) == 0
    (out / "stale.txt").write_text("left over")
    assert run_demo(out, out=lambda _: None) == 0
    assert not (out / "stale.txt").exists()


def test_refuses_to_wipe_a_folder_that_is_not_a_demo_output(offline, tmp_path):
    other = tmp_path / "mine"
    other.mkdir()
    (other / "precious.txt").write_text("keep")
    lines: list[str] = []
    assert run_demo(other, out=lines.append) != 0
    assert (other / "precious.txt").read_text() == "keep" and not (other / MARKER).exists()
    assert "not touching it" in lines[0]
    f = tmp_path / "file"
    f.write_text("x")
    assert run_demo(f, out=lambda _: None) != 0 and f.read_text() == "x"


def test_an_empty_existing_folder_is_fine(offline, tmp_path):
    out = tmp_path / "empty"
    out.mkdir()
    assert run_demo(out, out=lambda _: None) == 0


def test_cli_demo_subcommand(offline, tmp_path, capsys):
    assert cli.main(["demo", "--out", str(tmp_path / "viacli")]) == 0
    assert "demo: all" in capsys.readouterr().out
    assert cli.main(["demo"]) == 0  # default: work/demo under the current (empty) folder
    assert (offline / "work" / "demo" / "work" / "advice.md").is_file()


def test_canned_analysis_answers_only_the_advice_call():
    llm = CannedAnalysis()
    assert llm.structured(tool_name="record_advice", content=[])["year_plan"]
    assert llm.calls == ["record_advice"] and llm.usage is not None
    with pytest.raises(RuntimeError):
        llm.structured(tool_name="extract_document", content=[])


def test_canned_evidence_refs_exist_in_the_statements():
    advice = json.loads(fixture_text("advice-canned.json"))
    refs = {f"s{i}:r{n}" for i, y in enumerate((2022, 2023, 2024), 1)
            for n in range(2, len(fixture_text(f"statements-{y}.csv").splitlines()) + 1)}
    used = {r for k in ("opportunities", "obligations") for x in advice[k] for r in x.get("evidence", [])
            if re.fullmatch(r"s\d:r\d+", r)} | {c["target"] for c in advice["challenges"]}
    assert used and used <= refs


def test_identifier_scan_catches_planted_values():
    planted = ("iban DE89 3704 0044 0532 0130 00, id 12 345 678 901; nr 181/815/08155 or 2181508150 "
               "mail max.muster@example.com; amounts 41250,00 1.234,56 and dates 01.02.2025 are fine")
    assert identifiers_in(planted) == {"DE89 3704 0044 0532 0130 00", "12 345 678 901", "181/815/08155",
                                       "2181508150", "max.muster@example.com"}


def test_demo_output_fixtures_and_sources_hold_no_identifiers(offline, tmp_path):
    from importlib import resources

    lines: list[str] = []
    out = tmp_path / "demo"
    assert run_demo(out, out=lines.append) == 0
    texts = {"stdout": "\n".join(lines)}
    texts |= {str(f): f.read_text(encoding="utf-8") for f in out.rglob("*") if f.is_file() and f.suffix != ".jpg"}
    root = resources.files("steuerkit.demo")
    for f in [*root.iterdir(), *root.joinpath("fixtures").iterdir()]:
        if f.is_file() and f.name.endswith((".py", ".json", ".md", ".csv")):
            texts[f.name] = f.read_text(encoding="utf-8")
    assert {"advice-canned.json", "profile.json", "ledger-2023.json", "precheck-2023.md", "taxfix_phone.py"} <= set(texts)
    found = {k: identifiers_in(t) for k, t in texts.items()}
    assert FAKE_IBAN in found["taxfix_phone.py"]                      # the scan does see the placeholder
    leaked = {k: v - PLACEHOLDERS for k, v in found.items() if v - PLACEHOLDERS}
    assert not leaked
