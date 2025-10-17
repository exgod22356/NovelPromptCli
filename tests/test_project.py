from io import StringIO

from rich.console import Console

from novelpromptcli.project import ProjectManager, sanitize_project_id


def test_sanitize_project_id_normalizes_input():
    assert sanitize_project_id(" My Project ! ") == "my-project"
    assert sanitize_project_id("123_project") == "123_project"
    assert sanitize_project_id("Novel -- Saga") == "novel-saga"
    assert sanitize_project_id("...polish...") == "polish"


def test_project_manager_env_selection_creates_structure(tmp_path, monkeypatch):
    base_dir = tmp_path / "project"
    manager = ProjectManager(base_dir=base_dir)
    monkeypatch.setenv("NOVELPROMPT_PROJECT", "New Story")
    console = Console(file=StringIO())

    context = manager.ensure_selected_project(console)

    assert context is not None
    assert context.id == "new-story"
    assert context.templates_dir.exists()
    assert context.variables_path.exists()
    assert context.aliases_path.exists()
    assert context.outputs_dir.exists()
    assert context.logs_dir.exists()

    monkeypatch.delenv("NOVELPROMPT_PROJECT", raising=False)