"""Project management utilities for NovelPromptCli."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import typer
from prompt_toolkit.shortcuts import input_dialog, radiolist_dialog
from rich.console import Console

__all__ = ["ProjectContext", "ProjectManager", "sanitize_project_id"]

_PROJECT_ROOT_NAME = "project"
_RESERVED_NAMES = {"__create__", "__global__"}
_DEFAULT_DIRECTORIES = ("templates", "outputs", "logs")
_DEFAULT_FILES = ("variables.json", "aliases.json", "config.json")


@dataclass(frozen=True)
class ProjectContext:
    """Resolved project paths."""

    id: str
    root: Path

    @property
    def templates_dir(self) -> Path:
        return self.root / "templates"

    @property
    def outputs_dir(self) -> Path:
        return self.root / "outputs"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def variables_path(self) -> Path:
        return self.root / "variables.json"

    @property
    def aliases_path(self) -> Path:
        return self.root / "aliases.json"

    @property
    def config_path(self) -> Path:
        return self.root / "config.json"

    def ensure_structure(self) -> None:
        for name in _DEFAULT_DIRECTORIES:
            (self.root / name).mkdir(parents=True, exist_ok=True)
        for name in _DEFAULT_FILES:
            path = self.root / name
            if not path.exists():
                path.write_text("{}" if name.endswith(".json") else "", encoding="utf-8")


class ProjectManager:
    """Manage creation and discovery of project workspaces."""

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        cwd = Path.cwd()
        self.base_dir = (base_dir or (cwd / _PROJECT_ROOT_NAME)).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    def list_projects(self) -> List[ProjectContext]:
        contexts: List[ProjectContext] = []
        if not self.base_dir.exists():
            return contexts
        for path in sorted(self.base_dir.iterdir()):
            if path.is_dir():
                project_id = path.name
                if project_id in _RESERVED_NAMES:
                    continue
                context = ProjectContext(id=project_id, root=path)
                contexts.append(context)
        return contexts

    def load_project(self, project_id: str) -> ProjectContext:
        project_path = self.base_dir / project_id
        context = ProjectContext(id=project_id, root=project_path)
        context.ensure_structure()
        return context

    def ensure_selected_project(self, console: Console) -> Optional[ProjectContext]:
        env_selection = os.getenv("NOVELPROMPT_PROJECT")
        if env_selection:
            sanitized = sanitize_project_id(env_selection)
            if sanitized:
                return self._load_or_create(sanitized, console)

        values = self._build_selection_options(console)
        selection = self._prompt_selection(values, console)
        if selection == "__create__":
            return self._handle_create(console)
        if selection in (None, "__global__"):
            return None
        return self._load_or_create(selection, console)

    # ------------------------------------------------------------------
    def _handle_create(self, console: Console) -> Optional[ProjectContext]:
        while True:
            project_id = self._prompt_project_id(console)
            if project_id is None:
                return None
            sanitized = sanitize_project_id(project_id)
            if not sanitized:
                console.print("[red]Project name must contain letters or numbers.[/red]")
                continue
            if sanitized in _RESERVED_NAMES:
                console.print(f"[red]'{sanitized}' is reserved. Choose another name.[/red]")
                continue
            target = self.base_dir / sanitized
            if target.exists():
                console.print(f"[red]Project '{sanitized}' already exists.[/red]")
                continue
            context = ProjectContext(id=sanitized, root=target)
            context.ensure_structure()
            console.print(f"[green]Created project '{sanitized}' at {context.root}[/green]")
            return context

    def _build_selection_options(self, console: Console) -> Sequence[Tuple[str, str]]:
        projects = self.list_projects()
        options: List[Tuple[str, str]] = [("__global__", "Use global (no project)")]
        for project in projects:
            options.append((project.id, project.id))
        options.append(("__create__", "Create a new project"))
        return options

    def _prompt_selection(
        self, values: Sequence[Tuple[str, str]], console: Console
    ) -> Optional[str]:
        if not values:
            return None
        if _supports_fullscreen_ui():
            try:
                result = radiolist_dialog(
                    title="Select Project",
                    text="Choose project context for this session",
                    values=list(values),
                ).run()
                if result is not None:
                    return result
            except (EOFError, KeyboardInterrupt):
                return None
        # fallback to numeric selection
        console.print("[bold]Select project:[/bold]")
        for idx, (_, label) in enumerate(values, start=1):
            console.print(f"  [cyan]{idx}[/cyan] {label}")
        while True:
            try:
                choice = typer.prompt("Enter choice", default="1")
            except (EOFError, KeyboardInterrupt, typer.Abort):
                return None
            if not choice.strip():
                return values[0][0]
            if not choice.isdigit():
                console.print("[red]Enter a number.[/red]")
                continue
            index = int(choice) - 1
            if 0 <= index < len(values):
                return values[index][0]
            console.print("[red]Invalid selection.[/red]")

    def _prompt_project_id(self, console: Console) -> Optional[str]:
        if _supports_fullscreen_ui():
            try:
                result = input_dialog(title="Create Project", text="Enter project name").run()
                if result is not None:
                    return result
            except (EOFError, KeyboardInterrupt):
                return None
        try:
            return typer.prompt("Project name", default="")
        except (EOFError, KeyboardInterrupt, typer.Abort):
            return None

    def _load_or_create(self, project_id: str, console: Console) -> Optional[ProjectContext]:
        project_id = sanitize_project_id(project_id)
        if not project_id:
            console.print("[red]Invalid project identifier.[/red]")
            return None
        context = ProjectContext(id=project_id, root=self.base_dir / project_id)
        context.ensure_structure()
        return context


def sanitize_project_id(raw: str) -> str:
    text = raw.strip().lower()
    text = text.replace(" ", "-")
    text = re.sub(r"[^0-9a-zA-Z._-]", "", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-._")


def _supports_fullscreen_ui() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()
