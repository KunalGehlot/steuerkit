import json
from types import SimpleNamespace

from steuerkit.config import LLMConfig
from steuerkit.llm import ClaudeCodeLLM, make_llm


def _runner(outputs, seen):
    def run(cmd, input, **kw):
        seen.append((cmd, json.loads(input)))
        out = outputs.pop(0)
        lines = [json.dumps({"type": "system", "subtype": "init"}), json.dumps(out)]
        return SimpleNamespace(returncode=0, stdout="\n".join(lines), stderr="")
    return run


def test_structured_sends_content_and_returns_structured_output():
    seen = []
    result = {"type": "result", "is_error": False, "structured_output": {"x": 1},
              "usage": {"input_tokens": 3, "output_tokens": 4, "cache_creation_input_tokens": 5}}
    llm = ClaudeCodeLLM(LLMConfig(), runner=_runner([result], seen))
    content = [{"type": "text", "text": "hi", "cache_control": {"type": "ephemeral"}}]
    out = llm.structured(system=[{"type": "text", "text": "SYS"}], content=content, tool_name="t",
                         description="d", schema={"type": "object"})
    assert out == {"x": 1}
    cmd, msg = seen[0]
    assert msg["message"]["content"] == [{"type": "text", "text": "hi"}]
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5"
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--system-prompt") + 1].startswith("SYS")
    assert llm.usage.calls == 1 and llm.usage.cache_write_tokens == 5


def test_retries_after_an_error_result(monkeypatch):
    seen = []
    bad = {"type": "result", "is_error": True, "subtype": "error_max_turns", "result": "x"}
    good = {"type": "result", "is_error": False, "structured_output": {"ok": True}}
    llm = ClaudeCodeLLM(LLMConfig(max_retries=2), runner=_runner([bad, good], seen))
    monkeypatch.setattr("steuerkit.llm.time.sleep", lambda s: None)
    out = llm.structured(system="S", content=[{"type": "text", "text": "x"}], tool_name="t", description="d",
                         schema={"type": "object"})
    assert out == {"ok": True} and len(seen) == 2


def test_make_llm_picks_backend():
    assert isinstance(make_llm(LLMConfig()), ClaudeCodeLLM)
    assert not isinstance(make_llm(LLMConfig(backend="api")), ClaudeCodeLLM)


def _raising_runner(calls, then=None):
    import subprocess

    def run(cmd, input, **kw):
        calls.append(1)
        if len(calls) == 1 or then is None:
            raise subprocess.TimeoutExpired(cmd, 1)
        return SimpleNamespace(returncode=0, stdout=json.dumps(then), stderr="")
    return run


def test_timeout_is_retried(monkeypatch):
    calls, sleeps = [], []
    good = {"type": "result", "is_error": False, "structured_output": {"ok": True}}
    monkeypatch.setattr("steuerkit.llm.time.sleep", sleeps.append)
    llm = ClaudeCodeLLM(LLMConfig(max_retries=2), runner=_raising_runner(calls, good))
    out = llm.structured(system="S", content=[{"type": "text", "text": "x"}], tool_name="t", description="d",
                         schema={"type": "object"})
    assert out == {"ok": True} and len(calls) == 2 and len(sleeps) == 1


def test_persistent_timeout_fails_without_sleeping_after_the_last_attempt(monkeypatch):
    import pytest

    calls, sleeps = [], []
    monkeypatch.setattr("steuerkit.llm.time.sleep", sleeps.append)
    llm = ClaudeCodeLLM(LLMConfig(max_retries=3), runner=_raising_runner(calls))
    with pytest.raises(RuntimeError, match="timed out"):
        llm.structured(system="S", content=[{"type": "text", "text": "x"}], tool_name="t", description="d",
                       schema={"type": "object"})
    assert len(calls) == 3 and len(sleeps) == 2
