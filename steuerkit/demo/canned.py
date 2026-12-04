"""A stand-in for the model in the demo: returns a pre-written analysis and refuses anything else."""
from __future__ import annotations

import copy
import json
from importlib import resources
from typing import Any

from steuerkit.llm import Usage

CANNED_LABEL = "CANNED EXAMPLE TEXT, not a model result"


def fixture_path(name: str):
    """The packaged demo fixture `name` (a Traversable, readable from a wheel as well as from a checkout)."""
    return resources.files("steuerkit.demo").joinpath("fixtures", name)


def fixture_text(name: str) -> str:
    return fixture_path(name).read_text(encoding="utf-8")


class CannedAnalysis:
    """Quacks like the structured LLM that `run_advise` expects, but never calls a model."""

    def __init__(self) -> None:
        self.usage = Usage()
        self.calls: list[str] = []

    def structured(self, **kw: Any) -> dict:
        tool = kw.get("tool_name")
        if tool != "record_advice":
            raise RuntimeError(f"the demo has no model: refused call {tool!r}")
        self.calls.append(tool)
        return copy.deepcopy(json.loads(fixture_text("advice-canned.json")))
