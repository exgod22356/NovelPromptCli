from __future__ import annotations

from io import StringIO

from rich.console import Console

from novelpromptcli.cli import apply_variable_defaults
from novelpromptcli.templates import TemplateDefinition, TemplateParameter, TemplateParameterType
from novelpromptcli.variables import VariableStore, parse_variable_value


class DummyState:
    def __init__(self, console: Console, project_store: VariableStore | None, global_store: VariableStore | None) -> None:
        self.console = console
        self.project_variables = project_store
        self.global_variables = global_store
        self.injected_variables: dict[str, object] = {}
        self.injected_variable_scope: dict[str, str] = {}


def _build_template() -> TemplateDefinition:
    return TemplateDefinition(
        id="scene",
        prompt="Hello",
        parameters={
            "background": TemplateParameter(type=TemplateParameterType.STRING, required=False),
            "tone": TemplateParameter(type=TemplateParameterType.STRING, required=False),
        },
    )


def test_parse_variable_value_accepts_json():
    value = parse_variable_value('{"name": "Alice"}')
    assert value == {"name": "Alice"}


def test_apply_variable_defaults_prefers_project(tmp_path):
    console = Console(file=StringIO())
    global_store = VariableStore(tmp_path / "global.json")
    project_store = VariableStore(tmp_path / "project.json")
    global_store.set("background", "global")
    project_store.set("background", "project")
    state = DummyState(console, project_store, global_store)

    template = _build_template()
    result = apply_variable_defaults(template, {}, state)

    assert result["background"] == "project"
    assert state.injected_variable_scope["background"] == "project"
    console_output = console.file.getvalue()
    assert "exists in both" in console_output


def test_apply_variable_defaults_falls_back_to_global(tmp_path):
    console = Console(file=StringIO())
    global_store = VariableStore(tmp_path / "global.json")
    global_store.set("tone", "calm")
    state = DummyState(console, project_store=None, global_store=global_store)

    template = _build_template()
    result = apply_variable_defaults(template, {}, state)

    assert result["tone"] == "calm"
    assert state.injected_variable_scope["tone"] == "global"
    assert "tone" not in console.file.getvalue()
