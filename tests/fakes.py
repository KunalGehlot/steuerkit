"""Test doubles: the XCUITest-style XML builders (from steuerkit.adapters.taxfix.device.fixture) and a fake structured LLM."""
from __future__ import annotations

from typing import Any, Callable

from steuerkit.config import LLMConfig
from steuerkit.adapters.taxfix.device.fixture import H, W, app_xml, el
from steuerkit.llm import Usage

__all__ = ["H", "W", "app_xml", "el", "FakeStructuredLLM"]


class FakeStructuredLLM:
    """structured(): answers by tool name."""

    def __init__(self, handlers: dict[str, Callable[[list[dict]], dict]], model: str = "fake-model"):
        self.handlers = handlers
        self.cfg = LLMConfig(extract_model=model)
        self.usage = Usage()
        self.calls: list[str] = []
        self.systems: list[Any] = []

    def structured(self, *, tool_name: str, content: list[dict], **kw: Any) -> dict:
        self.calls.append(tool_name)
        self.systems.append(kw.get("system"))
        return self.handlers[tool_name](content)
