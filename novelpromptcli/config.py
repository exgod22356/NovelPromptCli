"""Configuration management for NovelPromptCli."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Set

from pydantic import BaseModel, Field, field_validator

ENV_PREFIX = "NOVELPROMPT_"
ENV_API_KEY = f"{ENV_PREFIX}API_KEY"
ENV_API_BASE = f"{ENV_PREFIX}API_BASE"
ENV_DEFAULT_MODEL = f"{ENV_PREFIX}DEFAULT_MODEL"
ENV_CHAT_MODEL = f"{ENV_PREFIX}CHAT_MODEL"
ENV_TIMEOUT = f"{ENV_PREFIX}TIMEOUT"

_DEFAULT_API_BASE = "https://api.openai.com/v1"
_DEFAULT_TIMEOUT = 60
_DEFAULT_CONFIG_DIR_NAME = ".novelpromptcli"
_DEFAULT_TEMPLATES_SUBDIR = "templates"
_DEFAULT_OUTPUT_DIR = "novel_outputs"
_DEFAULT_LOG_DIR = "logs"


class AppConfig(BaseModel):
    """Serializable configuration payload."""

    api_key: Optional[str] = Field(default=None)
    api_base: Optional[str] = Field(default=_DEFAULT_API_BASE)
    default_model: Optional[str] = None
    chat_model: Optional[str] = None
    timeout: int = Field(default=_DEFAULT_TIMEOUT, ge=1, le=600)
    templates_dir: Optional[Path] = None
    logs_dir: Optional[Path] = None
    outputs_dir: Optional[Path] = None
    save_full_log: bool = Field(default=False)
    log_level: str = Field(default="INFO")
    stream: bool = Field(default=True)
    log_retention_days: int = Field(default=30, ge=1, le=3650)

    model_config = {
        "validate_assignment": True,
        "arbitrary_types_allowed": True,
    }

    @field_validator("templates_dir", "logs_dir", "outputs_dir", mode="before")
    @classmethod
    def _ensure_path(cls, value: Any) -> Optional[Path]:
        if value is None or value == "":
            return None
        return Path(value).expanduser()


class ConfigManager:
    """High level helper to load, merge, and persist configuration."""

    def __init__(
        self,
        config: AppConfig,
        source_path: Path,
        parent: Optional["ConfigManager"] = None,
        explicit_keys: Optional[Set[str]] = None,
    ) -> None:
        self._config = config
        self._source_path = source_path
        self._config_dir = source_path.parent
        self._parent = parent
        self._explicit_keys: Set[str] = set(explicit_keys or set())

    # ------------------------------------------------------------------
    # Loading / Saving
    # ------------------------------------------------------------------
    @classmethod
    def load(
        cls,
        path: Optional[Path] = None,
        parent: Optional["ConfigManager"] = None,
    ) -> "ConfigManager":
        path = path or default_config_path()
        config_dir = path.parent
        config_dir.mkdir(parents=True, exist_ok=True)

        if path.exists():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:  # pragma: no cover
                raise ValueError(f"Invalid config JSON at {path}: {exc}") from exc
        else:
            payload = {}

        explicit_keys = {str(key) for key in payload.keys()}

        config = AppConfig.model_validate(payload)
        config = cls._apply_env_overrides(config)

        return cls(config=config, source_path=path, parent=parent, explicit_keys=explicit_keys)

    def save(self) -> None:
        data = self._config.model_dump(mode="json", exclude_none=True)
        if self._explicit_keys:
            data = {key: value for key, value in data.items() if key in self._explicit_keys}
        self._source_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------------
    # Resolved paths & properties
    # ------------------------------------------------------------------
    @property
    def config(self) -> AppConfig:
        return self._config

    @property
    def config_dir(self) -> Path:
        return self._config_dir

    @property
    def parent(self) -> Optional["ConfigManager"]:
        return self._parent

    def templates_dir(self, cwd: Optional[Path] = None) -> Path:
        if self._config.templates_dir:
            return self._config.templates_dir
        cwd = cwd or Path.cwd()
        return cwd / _DEFAULT_CONFIG_DIR_NAME / _DEFAULT_TEMPLATES_SUBDIR

    def outputs_dir(self, cwd: Optional[Path] = None) -> Path:
        if self._config.outputs_dir:
            return self._config.outputs_dir
        cwd = cwd or Path.cwd()
        return cwd / _DEFAULT_OUTPUT_DIR

    def logs_dir(self) -> Path:
        if self._config.logs_dir:
            return self._config.logs_dir
        return default_config_dir() / _DEFAULT_LOG_DIR

    def api_key(self) -> Optional[str]:
        env_value = os.getenv(ENV_API_KEY)
        if env_value:
            return env_value.strip()
        if self._config.api_key:
            return self._config.api_key
        if self._parent:
            return self._parent.api_key()
        return None

    def masked_api_key(self) -> str:
        value = self.api_key()
        return mask_secret(value)

    def api_base(self) -> str:
        env_value = os.getenv(ENV_API_BASE)
        if env_value:
            return env_value.strip()
        if "api_base" in self._explicit_keys or not self._parent:
            return self._config.api_base or _DEFAULT_API_BASE
        return self._parent.api_base()

    def default_model(self) -> Optional[str]:
        env_value = os.getenv(ENV_DEFAULT_MODEL)
        if env_value:
            return env_value.strip()
        if self._config.default_model is not None or not self._parent:
            return self._config.default_model
        return self._parent.default_model()

    def chat_model(self) -> Optional[str]:
        env_value = os.getenv(ENV_CHAT_MODEL)
        if env_value:
            return env_value.strip()
        if self._config.chat_model is not None or not self._parent:
            return self._config.chat_model
        return self._parent.chat_model()

    def timeout(self) -> int:
        env_value = os.getenv(ENV_TIMEOUT)
        if env_value:
            try:
                return max(1, int(env_value))
            except ValueError:  # pragma: no cover
                pass
        if "timeout" not in self._explicit_keys and self._parent:
            return self._parent.timeout()
        return self._config.timeout

    def stream(self) -> bool:
        if "stream" not in self._explicit_keys and self._parent:
            return self._parent.stream()
        return bool(self._config.stream)

    def save_full_log(self) -> bool:
        if "save_full_log" not in self._explicit_keys and self._parent:
            return self._parent.save_full_log()
        return bool(self._config.save_full_log)

    def log_level(self) -> str:
        if "log_level" not in self._explicit_keys and self._parent:
            return self._parent.log_level()
        return self._config.log_level

    def log_retention_days(self) -> int:
        if "log_retention_days" not in self._explicit_keys and self._parent:
            return self._parent.log_retention_days()
        return self._config.log_retention_days

    def update_key(self, key: str, value: Any) -> None:
        if not hasattr(self._config, key):
            raise KeyError(f"Unknown config key: {key}")
        setattr(self._config, key, value)
        if value is None:
            self._explicit_keys.discard(key)
        else:
            self._explicit_keys.add(key)

    def as_display_dict(self, cwd: Optional[Path] = None) -> Dict[str, Any]:
        cwd = cwd or Path.cwd()
        return {
            "config_file": str(self._source_path),
            "templates_dir": str(self.templates_dir(cwd)),
            "logs_dir": str(self.logs_dir()),
            "outputs_dir": str(self.outputs_dir(cwd)),
            "api_key": self.masked_api_key(),
            "api_base": self.api_base(),
            "default_model": self.default_model(),
            "chat_model": self.chat_model(),
            "timeout": self.timeout(),
            "save_full_log": self.save_full_log(),
            "log_level": self.log_level(),
            "stream": self.stream(),
            "log_retention_days": self.log_retention_days(),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    @staticmethod
    def allowed_keys() -> Set[str]:
        return set(AppConfig.model_fields.keys())

    @staticmethod
    def _apply_env_overrides(config: AppConfig) -> AppConfig:
        data = config.model_dump()
        if os.getenv(ENV_API_BASE):
            data["api_base"] = os.getenv(ENV_API_BASE)
        if os.getenv(ENV_DEFAULT_MODEL):
            data["default_model"] = os.getenv(ENV_DEFAULT_MODEL)
        if os.getenv(ENV_CHAT_MODEL):
            data["chat_model"] = os.getenv(ENV_CHAT_MODEL)
        if os.getenv(ENV_TIMEOUT):
            try:
                data["timeout"] = max(1, int(os.getenv(ENV_TIMEOUT, "")))
            except ValueError:  # pragma: no cover
                pass
        return AppConfig.model_validate(data)


# ----------------------------------------------------------------------
# Helper functions
# ----------------------------------------------------------------------

def default_config_dir() -> Path:
    return Path.home() / _DEFAULT_CONFIG_DIR_NAME


def default_config_path() -> Path:
    return default_config_dir() / "config.json"


def mask_secret(value: Optional[str]) -> str:
    if not value:
        return "<unset>"
    stripped = value.strip()
    if len(stripped) <= 8:
        return stripped[:1] + "****"
    return f"{stripped[:4]}****{stripped[-4:]}"
