"""Thin wrapper around the model: the Anthropic Messages API or the logged-in Claude Code CLI.

One call shape: structured() forces one tool call (API) or one structured output (CLI) and returns its JSON,
used by ingest (extraction, classification) and advise.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any

from steuerkit.config import LLMConfig

_USAGE_LOCK = threading.Lock()


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def add(self, u: Any) -> None:
        if u is None:
            return
        get = u.get if isinstance(u, dict) else (lambda k, d=0: getattr(u, k, d))
        with _USAGE_LOCK:  # calls run in parallel threads
            self.calls += 1
            self.input_tokens += get("input_tokens", 0) or 0
            self.output_tokens += get("output_tokens", 0) or 0
            self.cache_read_tokens += get("cache_read_input_tokens", 0) or 0
            self.cache_write_tokens += get("cache_creation_input_tokens", 0) or 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


class LLM:
    def __init__(self, cfg: LLMConfig, client: Any = None):
        self.cfg = cfg
        self._client = client
        self.usage = Usage()

    @property
    def client(self) -> Any:
        if self._client is None:
            import anthropic  # imported lazily so tests run without an API key

            self._client = anthropic.Anthropic(max_retries=self.cfg.max_retries)
        return self._client

    def _create(self, **kwargs: Any) -> Any:
        resp = self.client.messages.create(**kwargs)
        self.usage.add(getattr(resp, "usage", None))
        return resp

    def structured(
        self,
        *,
        system: str | list[dict],
        content: list[dict],
        tool_name: str,
        description: str,
        schema: dict,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> dict:
        resp = self._create(
            model=model or self.cfg.extract_model,
            max_tokens=max_tokens or self.cfg.max_tokens,
            system=system,
            tools=[{"name": tool_name, "description": description, "input_schema": schema}],
            tool_choice={"type": "tool", "name": tool_name},
            messages=[{"role": "user", "content": content}],
        )
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use" and block.name == tool_name:
                return dict(block.input)
        raise RuntimeError(f"Model did not call {tool_name}; stop_reason={getattr(resp, 'stop_reason', '?')}")


def make_llm(cfg: LLMConfig) -> "LLM | ClaudeCodeLLM":
    """The backend chosen in config.yaml (llm.backend)."""
    return ClaudeCodeLLM(cfg) if cfg.backend == "claude_code" else LLM(cfg)


def _system_text(system: str | list[dict]) -> str:
    if isinstance(system, str):
        return system
    return "\n\n".join(b.get("text", "") for b in system if b.get("type") == "text")


def _strip_cache(content: list[dict]) -> list[dict]:
    return [{k: v for k, v in b.items() if k != "cache_control"} for b in content]


class ClaudeCodeLLM:
    """Same interface as LLM, but each call is one `claude -p` run on the user's Claude Code login.

    The message content (text, PDFs, images) goes in unchanged as a stream-json user message, and
    the answer comes back through --json-schema as structured output. Tools, MCP servers, plugins,
    settings, skills and project instruction files are all switched off, and it runs in an empty temp
    directory, so the model sees only steuerkit's own system prompt and content.
    """

    def __init__(self, cfg: LLMConfig, runner: Any = None):
        self.cfg = cfg
        self.usage = Usage()
        self._run = runner or subprocess.run

    def _call(self, *, system: str | list[dict], content: list[dict], schema: dict, model: str) -> dict:
        msg = {"type": "user", "message": {"role": "user", "content": _strip_cache(content)}}
        cmd = [self.cfg.claude_bin, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
               "--verbose", "--json-schema", json.dumps(schema), "--system-prompt", _system_text(system),
               "--model", model, "--tools", "", "--no-session-persistence", "--safe-mode", "--strict-mcp-config",
               "--setting-sources", "", "--disable-slash-commands", "--no-chrome"]
        last_err = ""
        for attempt in range(max(1, self.cfg.max_retries)):
            try:
                with tempfile.TemporaryDirectory(prefix="steuerkit-llm-") as cwd:
                    p = self._run(cmd, input=json.dumps(msg) + "\n", capture_output=True, text=True,
                                  timeout=self.cfg.call_timeout, cwd=cwd)
            except subprocess.TimeoutExpired:
                last_err = f"timed out after {self.cfg.call_timeout}s"
                if attempt + 1 < max(1, self.cfg.max_retries):
                    time.sleep(min(60, 5 * (attempt + 1)))
                continue
            result = None
            for line in (p.stdout or "").splitlines():
                line = line.strip()
                if line.startswith("{"):
                    try:
                        ev = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if ev.get("type") == "result":
                        result = ev
            if result is not None:
                self.usage.add(result.get("usage"))
                out = result.get("structured_output")
                if not result.get("is_error") and isinstance(out, dict):
                    return out
                last_err = f"{result.get('subtype')}: {str(result.get('result'))[:300]}"
            else:
                last_err = f"exit {p.returncode}: {(p.stderr or p.stdout or '')[-300:]}"
            if attempt + 1 < max(1, self.cfg.max_retries):
                time.sleep(min(60, 5 * (attempt + 1)))
        raise RuntimeError(f"claude -p failed after {self.cfg.max_retries} attempts — {last_err}")

    def structured(self, *, system: str | list[dict], content: list[dict], tool_name: str, description: str,
                   schema: dict, model: str | None = None, max_tokens: int | None = None) -> dict:
        system_text = _system_text(system) + f"\n\nAnswer by producing the structured output ({tool_name}): {description}"
        return self._call(system=system_text, content=content, schema=schema, model=model or self.cfg.extract_model)
