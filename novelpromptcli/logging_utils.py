"""Logging utilities for NovelPromptCli."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from rich.logging import RichHandler

DEFAULT_LOGGER_NAME = "novelpromptcli"


@dataclass
class LogEntry:
    """Structured payload describing a CLI interaction."""

    # default timestamp should be timezone-aware UTC
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    session_id: Optional[str] = None
    command: Optional[str] = None
    template_id: Optional[str] = None
    parameters: Dict[str, Any] = field(default_factory=dict)
    model: Optional[str] = None
    output_preview: Optional[str] = None
    output_full: Optional[str] = None
    error: Optional[str] = None
    user_input: Optional[str] = None
    command_args: List[str] = field(default_factory=list)
    api_request: Optional[Dict[str, Any]] = None
    api_response: Optional[Any] = None
    api_stream: Optional[List[Dict[str, Any]]] = None

    def to_dict(self, save_full: bool = False) -> Dict[str, Any]:
        data = {
            "timestamp": self.timestamp.isoformat(),
            "session_id": self.session_id,
            "command": self.command,
            "template_id": self.template_id,
            "parameters": self.parameters,
            "model": self.model,
            "output_preview": self.output_preview,
            "error": self.error,
            "user_input": self.user_input,
            "command_args": list(self.command_args),
            "api_request": self.api_request,
            "api_response": self.api_response,
            "api_stream": self.api_stream,
        }
        if save_full or self.output_full is not None:
            data["output_full"] = self.output_full
        return data


def configure_logging(log_dir: Path, level: str = "INFO") -> logging.Logger:
    """Configure application logger with console + file handlers."""

    logger = logging.getLogger(DEFAULT_LOGGER_NAME)
    logger.setLevel(level.upper())

    # Avoid duplicate handlers if configure called multiple times.
    if not logger.handlers:
        console_handler = RichHandler(rich_tracebacks=True, markup=True)
        console_handler.setLevel(level.upper())
        logger.addHandler(console_handler)

    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(current_log_path(log_dir), encoding="utf-8")
    file_handler.setLevel(level.upper())
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    file_handler.setFormatter(formatter)

    # Replace existing file handlers to use latest file.
    existing_file_handlers = [h for h in logger.handlers if isinstance(h, logging.FileHandler)]
    for handler in existing_file_handlers:
        logger.removeHandler(handler)
        handler.close()

    logger.addHandler(file_handler)
    logger.propagate = False
    return logger


def current_log_path(log_dir: Path, timestamp: Optional[datetime] = None) -> Path:
    # use timezone-aware UTC datetime to avoid DeprecationWarning for utcnow()
    stamp = (timestamp or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
    return log_dir / f"{stamp}.log"


def append_log_entry(entry: LogEntry, log_dir: Path, save_full: bool = False) -> Path:
    """Append a structured log entry to the log file."""

    log_dir.mkdir(parents=True, exist_ok=True)
    path = current_log_path(log_dir, entry.timestamp)
    record = entry.to_dict(save_full=save_full)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def purge_expired_logs(log_dir: Path, retention_days: int) -> List[Path]:
    """Remove log files older than the configured retention period."""

    if retention_days <= 0:
        return []
    removed: List[Path] = []
    # timezone-aware UTC datetime, then take the date portion
    cutoff_date = datetime.now(timezone.utc).date() - timedelta(days=retention_days - 1)
    for path in log_dir.glob("*.log"):
        try:
            stamp = datetime.strptime(path.stem, "%Y-%m-%d").date()
        except ValueError:
            continue
        if stamp < cutoff_date:
            try:
                path.unlink()
                removed.append(path)
            except OSError:
                continue
    return removed


def read_log_file(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    entries: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def tail_logs(log_dir: Path, limit: int) -> List[Dict[str, Any]]:
    log_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(log_dir.glob("*.log"), reverse=True)
    collected: List[Dict[str, Any]] = []
    for path in files:
        entries = read_log_file(path)
        collected.extend(reversed(entries))
        if len(collected) >= limit:
            break
    collected = list(reversed(collected))
    return collected[-limit:]
