"""Alias management utilities for NovelPromptCli."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List


class AliasStoreError(RuntimeError):
    """Raised when alias storage cannot be accessed."""


@dataclass
class AliasStore:
    path: Path

    def __post_init__(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("{}", encoding="utf-8")

    def load(self) -> Dict[str, List[str]]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:  # pragma: no cover - defensive
            raise AliasStoreError(f"Invalid JSON in {self.path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise AliasStoreError(f"Alias file {self.path} must contain a JSON object")
        result: Dict[str, List[str]] = {}
        for name, value in payload.items():
            if not isinstance(name, str):
                raise AliasStoreError(f"Alias name {name!r} must be a string")
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise AliasStoreError(f"Alias '{name}' must map to a list of strings")
            result[name] = list(value)
        return result

    def save(self, data: Dict[str, List[str]]) -> None:
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def set(self, name: str, command: List[str]) -> Dict[str, List[str]]:
        if not command:
            raise AliasStoreError("Alias command cannot be empty")
        data = self.load()
        data[name] = list(command)
        self.save(data)
        return data

    def remove(self, name: str) -> Dict[str, List[str]]:
        data = self.load()
        data.pop(name, None)
        self.save(data)
        return data

    def all(self) -> Dict[str, List[str]]:
        return self.load()

    def resolve(self, name: str) -> List[str] | None:
        return self.load().get(name)
