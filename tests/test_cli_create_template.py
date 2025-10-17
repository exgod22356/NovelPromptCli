from __future__ import annotations

import json
import logging
from io import StringIO
from pathlib import Path

import typer
from rich.console import Console

from novelpromptcli.aliases import AliasStore
from novelpromptcli import cli as cli_module
from novelpromptcli.cli import AppState, execute_template_creation
from novelpromptcli.config import AppConfig, ConfigManager
from novelpromptcli.project import ProjectContext, ProjectManager
from novelpromptcli.session import SessionState
from novelpromptcli.templates import TemplateRepository
from novelpromptcli.variables import VariableStore


def _build_state(tmp_path: Path, with_project: bool = True) -> AppState:
    config_path = tmp_path / "config.json"
    app_config = AppConfig(
        api_key="sk-test",
        default_model="gpt-test",
        templates_dir=tmp_path / "global_templates",
        logs_dir=tmp_path / "logs",
        outputs_dir=tmp_path / "outputs",
    )
    config_manager = ConfigManager(app_config, source_path=config_path)
    console = Console(file=StringIO())
    logger = logging.getLogger("novelpromptcli-tests")
    logger.handlers.clear()
    session = SessionState()
    project_manager = ProjectManager(base_dir=tmp_path / "project")

    project_context = None
    template_repo: TemplateRepository
    logs_dir = tmp_path / "logs"
    outputs_dir = tmp_path / "outputs"
    project_variables = None
    project_aliases = None

    if with_project:
        project_context = ProjectContext(id="demo", root=tmp_path / "project" / "demo")
        project_context.ensure_structure()
        template_repo = TemplateRepository(project_context.templates_dir)
        logs_dir = project_context.logs_dir
        outputs_dir = project_context.outputs_dir
        project_variables = VariableStore(project_context.variables_path)
        project_aliases = AliasStore(project_context.aliases_path)
    else:
        template_repo = TemplateRepository(config_manager.templates_dir(tmp_path))

    global_variables = VariableStore(config_manager.config_dir / "variables.json")
    global_aliases = AliasStore(config_manager.config_dir / "global_aliases.json")

    return AppState(
        config_manager=config_manager,
        template_repo=template_repo,
        session=session,
        logger=logger,
        console=console,
        cwd=tmp_path,
        project_manager=project_manager,
        project=project_context,
        logs_dir=logs_dir,
        outputs_dir=outputs_dir,
        project_variables=project_variables,
        global_variables=global_variables,
        project_aliases=project_aliases,
        global_aliases=global_aliases,
    )


def test_execute_template_creation_saves_project_template(tmp_path, monkeypatch):
    state = _build_state(tmp_path, with_project=True)

    template_payload = json.dumps(
        {
            "id": "story_seed",
            "prompt": "Write about {{ protagonist }} in {{ setting }}.",
            "parameters": {
                "protagonist": {"type": "string", "required": True},
                "setting": {"type": "string", "required": False, "default": "forest"},
            },
        }
    )

    monkeypatch.setattr(
        cli_module,
        "generate_template_proposal",
        lambda state, api_key, model, source: template_payload,
    )

    execute_template_creation(state, "project", ["Example inspiration"], [], include_history=False)

    target_path = state.template_repo.path_for("story_seed")
    assert target_path.exists()
    saved = json.loads(target_path.read_text(encoding="utf-8"))
    assert saved["id"] == "story_seed"
    assert "prompt" in saved


def test_execute_template_creation_handles_id_conflict(tmp_path, monkeypatch):
    state = _build_state(tmp_path, with_project=True)

    template_payload = json.dumps(
        {
            "id": "run",  # conflicts with existing command
            "prompt": "Write a short scene.",
            "parameters": {},
        }
    )

    monkeypatch.setattr(
        cli_module,
        "generate_template_proposal",
        lambda state, api_key, model, source: template_payload,
    )

    prompts = iter(["custom_scene"])
    monkeypatch.setattr(typer, "prompt", lambda *args, **kwargs: next(prompts))
    monkeypatch.setattr(typer, "confirm", lambda *args, **kwargs: False)

    execute_template_creation(state, "project", ["Conflicting inspiration"], [], include_history=False)

    target_path = state.template_repo.path_for("custom_scene")
    assert target_path.exists()
    saved = json.loads(target_path.read_text(encoding="utf-8"))
    assert saved["id"] == "custom_scene"