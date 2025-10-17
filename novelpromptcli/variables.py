"""Variable management utilities for NovelPromptCli."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional


class VariableStoreError(RuntimeError):
    """Raised when variable storage cannot be accessed."""


@dataclass
class VariableStore:
    """Simple JSON-backed key/value store for template variables."""

    path: Path

    def __post_init__(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("{}", encoding="utf-8")

    def load(self) -> Dict[str, Any]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:  # pragma: no cover - defensive
            raise VariableStoreError(f"Invalid JSON in {self.path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise VariableStoreError(f"Variable store at {self.path} must contain a JSON object")
        return payload

    def save(self, data: Dict[str, Any]) -> None:
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def get(self, key: str) -> Optional[Any]:
        return self.load().get(key)

    def set(self, key: str, value: Any) -> Dict[str, Any]:
        data = self.load()
        data[key] = value
        self.save(data)
        return data

    def unset(self, key: str) -> Dict[str, Any]:
        data = self.load()
        data.pop(key, None)
        self.save(data)
        return data

    def exists(self, key: str) -> bool:
        return key in self.load()

    def keys(self):  # pragma: no cover - convenience
        return self.load().keys()


def parse_variable_value(raw: str) -> Any:
    """Parse variable value from CLI input (JSON or plain string)."""

    text = raw.strip()
    if not text:
        return ""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return raw
