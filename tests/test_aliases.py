from __future__ import annotations

from io import StringIO
from types import SimpleNamespace

import pytest
import typer
from rich.console import Console

from novelpromptcli import cli as cli_module

from novelpromptcli.aliases import AliasStore
from novelpromptcli.cli import (
    _ensure_alias_available,
    expand_alias_args,
    resolve_alias_command,
    REPL_COMMANDS,
    execute_cli,
)
from novelpromptcli.repl import normalize_repl_args
from novelpromptcli.templates import TemplateRepository


def test_alias_store_roundtrip(tmp_path):
    store = AliasStore(tmp_path / "aliases.json")
    store.set("quick", ["run", "scene"])
    assert store.resolve("quick") == ["run", "scene"]
    store.remove("quick")
    assert store.resolve("quick") is None


def _make_state(console: Console, project_store: AliasStore | None, global_store: AliasStore | None):
    return SimpleNamespace(
        console=console,
        project_aliases=project_store,
        global_aliases=global_store,
        last_alias_used=None,
        last_alias_scope=None,
        last_alias_expansion=[],
    )


def test_expand_alias_args_prefers_project(tmp_path):
    console = Console(file=StringIO())
    project_store = AliasStore(tmp_path / "project_aliases.json")
    project_store.set("quick", ["run", "scene"])
    global_store = AliasStore(tmp_path / "global_aliases.json")
    global_store.set("quick", ["list-templates"])
    state = _make_state(console, project_store, global_store)

    result = expand_alias_args(["quick", "--tone", "calm"], state)

    assert result == ["run", "scene", "--tone", "calm"]
    assert state.last_alias_used == "quick"
    assert state.last_alias_scope == "project"
    assert state.last_alias_expansion == ["run", "scene"]


def test_expand_alias_args_no_match(tmp_path):
    console = Console(file=StringIO())
    global_store = AliasStore(tmp_path / "global_aliases.json")
    state = _make_state(console, project_store=None, global_store=global_store)

    result = expand_alias_args(["unknown"], state)

    assert result == ["unknown"]
    assert state.last_alias_used is None
    assert state.last_alias_scope is None
    assert state.last_alias_expansion == []


def test_ensure_alias_available_blocks_command_name(tmp_path):
    console = Console(file=StringIO())
    project_store = AliasStore(tmp_path / "project_aliases.json")
    state = _make_state(console, project_store, global_store=None)

    with pytest.raises(typer.Exit):
        _ensure_alias_available(state, "run", scope="project")

    output = console.file.getvalue()
    assert "conflicts with existing command" in output


def test_resolve_alias_command_checks_scopes(tmp_path):
    console = Console(file=StringIO())
    project_store = AliasStore(tmp_path / "project_aliases.json")
    project_store.set("quick", ["run"])
    state = _make_state(console, project_store, global_store=None)

    resolved = resolve_alias_command(state, "quick")

    assert resolved == (["run"], "project")


def test_normalize_repl_args_converts_template(tmp_path):
    template_repo = TemplateRepository(tmp_path / "templates")
    template_repo.path_for("text_polishing").write_text(
        '{"id": "text_polishing", "prompt": "{{ source_text }}"}',
        encoding="utf-8",
    )
    state = SimpleNamespace(template_repo=template_repo)

    result = normalize_repl_args(["text_polishing", "--tone", "warm"], state, REPL_COMMANDS)

    assert result == ["run", "text_polishing", "--tone", "warm"]


def test_execute_cli_template_alias(tmp_path, monkeypatch):
    console = Console(file=StringIO())
    template_repo = TemplateRepository(tmp_path / "templates")
    template_repo.path_for("text_polishing").write_text(
        '{"id": "text_polishing", "prompt": "{{ source_text }}"}',
        encoding="utf-8",
    )
    alias_store = AliasStore(tmp_path / "project_aliases.json")
    alias_store.set("tp", ["text_polishing"])

    state = SimpleNamespace(
        console=console,
        project_aliases=alias_store,
        global_aliases=None,
        last_alias_used=None,
        last_alias_scope=None,
        last_alias_expansion=[],
        template_repo=template_repo,
    )

    recorded = {}

    def fake_app(args, standalone_mode=False, obj=None):
        recorded["args"] = args
        recorded["obj"] = obj

    monkeypatch.setattr(cli_module, "app", fake_app)

    execute_cli(["tp", "--source_text", "Hello"], state)

    assert recorded["args"] == ["run", "text_polishing", "--source_text", "Hello"]
    assert recorded["obj"] is state
    assert state.last_alias_used == "tp"
    assert state.last_alias_scope == "project"
    assert state.last_alias_expansion == ["text_polishing"]
