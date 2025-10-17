"""Template loading, validation, and management."""

from __future__ import annotations

import json
import shutil
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator


class TemplateError(Exception):
    """Base exception for template processing."""


class MissingParameterError(TemplateError):
    def __init__(self, missing: List[str]):
        message = f"Missing required parameter(s): {', '.join(missing)}"
        super().__init__(message)
        self.missing = missing


class ParameterValidationError(TemplateError):
    def __init__(self, parameter: str, message: str):
        super().__init__(f"Parameter '{parameter}' invalid: {message}")
        self.parameter = parameter
        self.detail = message

TEMPLATE_FILE_EXTENSION = ".json"


class TemplateParameterType(str, Enum):
    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    ENUM = "enum"


class TemplateParameter(BaseModel):
    """Metadata describing a single parameter for a template."""

    type: TemplateParameterType
    default: Any = None
    required: bool = False
    desc: Optional[str] = None
    choices: Optional[List[Any]] = None

    @field_validator("choices")
    @classmethod
    def _validate_choices(cls, value: Optional[List[Any]], info: Any) -> Optional[List[Any]]:
        if value is None:
            return None
        if not value:
            raise ValueError("choices cannot be empty when provided")
        return value

    def coerce(self, raw: Any) -> Any:
        if raw is None or raw == "":
            return self.default

        if self.type == TemplateParameterType.STRING:
            return str(raw)

        if self.type == TemplateParameterType.NUMBER:
            try:
                if isinstance(raw, (int, float)):
                    return raw
                text = str(raw)
                if "." in text:
                    return float(text)
                return int(text)
            except ValueError as exc:
                raise ValueError(f"Expected number for parameter (got {raw!r})") from exc

        if self.type == TemplateParameterType.BOOLEAN:
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            if text in {"1", "true", "t", "yes", "y"}:
                return True
            if text in {"0", "false", "f", "no", "n"}:
                return False
            raise ValueError(f"Expected boolean value for parameter (got {raw!r})")

        if self.type == TemplateParameterType.ENUM:
            if self.choices is None:
                raise ValueError("enum parameter is missing choices definition")
            if raw in self.choices:
                return raw
            text = str(raw)
            if text in self.choices:
                return text
            raise ValueError(f"Value {raw!r} not in allowed choices {self.choices!r}")

        raise ValueError(f"Unsupported parameter type: {self.type}")

    def ensure_required(self, value: Any, name: str) -> Any:
        if self.required and (value is None or value == "") and self.default in (None, ""):
            raise ValueError(f"Missing required parameter: {name}")
        return value if value not in (None, "") else self.default


class TemplateDefinition(BaseModel):
    """Structured representation of a template."""

    id: str
    prompt: str
    name: Optional[str] = None
    description: Optional[str] = None
    model: Optional[str] = None
    parameters: Dict[str, TemplateParameter] = Field(default_factory=dict)
    tags: List[str] = Field(default_factory=list)
    save_as: Optional[str] = None
    streamable: bool = True

    @field_validator("id")
    @classmethod
    def _strip_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("template id cannot be empty")
        return value

    @field_validator("prompt")
    @classmethod
    def _validate_prompt(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("prompt cannot be empty")
        return value

    def required_parameters(self) -> List[str]:
        return [name for name, param in self.parameters.items() if param.required and param.default in (None, "")]

    def coerce_parameters(self, raw_params: Dict[str, Any]) -> Dict[str, Any]:
        coerced: Dict[str, Any] = {}
        missing: List[str] = []
        for name, param in self.parameters.items():
            raw_value = raw_params.get(name, None)
            try:
                value = param.ensure_required(raw_value, name)
            except ValueError:
                missing.append(name)
                continue
            if value is None:
                coerced[name] = None
                continue
            try:
                coerced[name] = param.coerce(value)
            except ValueError as exc:
                raise ParameterValidationError(name, str(exc)) from exc

        if missing:
            raise MissingParameterError(missing)
        # carry any extra values through unchanged (for logging)
        for name, value in raw_params.items():
            if name not in coerced:
                coerced[name] = value
        return coerced


class TemplateRepository:
    """Manage template files under a directory."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    def list_templates(self) -> List[TemplateDefinition]:
        templates: List[TemplateDefinition] = []
        for path in sorted(self.directory.glob(f"*{TEMPLATE_FILE_EXTENSION}")):
            try:
                templates.append(load_template_file(path))
            except ValidationError:
                continue
        return templates

    def get(self, template_id: str) -> TemplateDefinition:
        path = self.path_for(template_id)
        if not path.exists():
            raise FileNotFoundError(f"Template '{template_id}' not found in {self.directory}")
        return load_template_file(path)

    def add_from_file(self, source_path: Path, overwrite: bool = False) -> Path:
        if not source_path.exists():
            raise FileNotFoundError(f"Source template file not found: {source_path}")
        with source_path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
        template = TemplateDefinition.model_validate(payload)
        target_path = self.path_for(template.id)
        if target_path.exists() and not overwrite:
            raise FileExistsError(f"Template '{template.id}' already exists at {target_path}")
        target_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return target_path

    def save(self, template: TemplateDefinition, overwrite: bool = False) -> Path:
        path = self.path_for(template.id)
        if path.exists() and not overwrite:
            raise FileExistsError(f"Template '{template.id}' already exists at {path}")
        payload = template.model_dump(mode="json")
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def remove(self, template_id: str) -> Path:
        path = self.path_for(template_id)
        if not path.exists():
            raise FileNotFoundError(f"Template '{template_id}' not found")
        path.unlink()
        return path

    def path_for(self, template_id: str) -> Path:
        filename = f"{template_id}{TEMPLATE_FILE_EXTENSION}"
        return self.directory / filename

    def show(self, template_id: str) -> Dict[str, Any]:
        template = self.get(template_id)
        payload = template.model_dump(mode="json")
        return payload

    def copy_to_directory(self, template_id: str, target_dir: Path) -> Path:
        target_dir.mkdir(parents=True, exist_ok=True)
        source = self.path_for(template_id)
        if not source.exists():
            raise FileNotFoundError(f"Template '{template_id}' not found")
        target = target_dir / source.name
        shutil.copy2(source, target)
        return target


def load_template_file(path: Path) -> TemplateDefinition:
    with path.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    return TemplateDefinition.model_validate(payload)
