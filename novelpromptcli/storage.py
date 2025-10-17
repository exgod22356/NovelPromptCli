"""Utilities for saving generated text to disk."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional


_WORD_RE = re.compile(r"[\w\-]+", re.UNICODE)
_ILLEGAL_CHARS = re.compile(r"[^\w\-]+", re.UNICODE)


def slugify(text: str, fallback: str = "untitled") -> str:
    words = _WORD_RE.findall(text.strip().lower())
    if not words:
        return fallback
    primary = "-".join(words[:8])
    primary = _ILLEGAL_CHARS.sub("-", primary).strip("-")
    return primary or fallback


def auto_filename(content: str, extension: str = "md") -> str:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = slugify(content)
    return f"{slug}-{timestamp}.{extension}"


def ensure_unique_path(directory: Path, filename: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    base = Path(filename)
    candidate = directory / base
    counter = 1
    while candidate.exists():
        stem = base.stem
        suffix = base.suffix
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


def save_text(content: str, directory: Path, filename: Optional[str] = None, extension: str = "md") -> Path:
    if not filename:
        filename = auto_filename(content, extension=extension)
    elif not filename.endswith(f".{extension}"):
        filename = f"{filename}.{extension}"
    path = ensure_unique_path(directory, filename)
    path.write_text(content, encoding="utf-8")
    return path
