"""Content-addressed cache so re-running ingest doesn't pay twice for unchanged files."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any


class Cache:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    @staticmethod
    def key(*parts: bytes | str) -> str:
        h = hashlib.sha256()
        for p in parts:
            h.update(p if isinstance(p, bytes) else p.encode("utf-8"))
            h.update(b"\x00")
        return h.hexdigest()[:32]

    def get(self, key: str) -> Any | None:
        p = self.root / f"{key}.json"
        with self._lock:
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        return None

    def put(self, key: str, value: Any) -> None:
        text = json.dumps(value, ensure_ascii=False, default=str)
        with self._lock:  # temp file + replace: a reader never sees a half-written entry
            fd, tmp = tempfile.mkstemp(dir=self.root, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, self.root / f"{key}.json")


class NullCache(Cache):
    def __init__(self) -> None:  # noqa: D401 - no directory
        self.root = Path(".")

    def get(self, key: str) -> Any | None:
        return None

    def put(self, key: str, value: Any) -> None:
        return None
