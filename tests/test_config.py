import json
import os

from novelpromptcli.config import ConfigManager, mask_secret


def test_mask_secret():
    assert mask_secret(None) == "<unset>"
    masked = mask_secret("sk-12345678")
    assert masked.startswith("sk-1")
    assert masked.endswith("5678")


def test_config_env_overrides(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("NOVELPROMPT_API_KEY", "sk-env")
    monkeypatch.setenv("NOVELPROMPT_CHAT_MODEL", "gpt-chat")
    manager = ConfigManager.load(path)
    assert manager.api_key() == "sk-env"
    assert manager.chat_model() == "gpt-chat"
    monkeypatch.delenv("NOVELPROMPT_API_KEY")
    monkeypatch.delenv("NOVELPROMPT_CHAT_MODEL")

    manager = ConfigManager.load(path)
    manager.update_key("api_key", "sk-config")
    manager.update_key("chat_model", "gpt-config")
    manager.save()

    manager = ConfigManager.load(path)
    assert manager.api_key() == "sk-config"
    assert manager.chat_model() == "gpt-config"
    assert manager.config_dir == tmp_path


def test_project_config_inherits_and_persists(tmp_path):
    global_path = tmp_path / "global.json"
    global_path.write_text(json.dumps({"default_model": "gpt-global"}), encoding="utf-8")
    global_manager = ConfigManager.load(global_path)

    project_root = tmp_path / "project-root"
    project_root.mkdir()
    project_config_path = project_root / "config.json"
    project_config_path.write_text("{}", encoding="utf-8")

    project_manager = ConfigManager.load(project_config_path, parent=global_manager)
    assert project_manager.default_model() == "gpt-global"

    project_manager.update_key("default_model", "gpt-project")
    project_manager.save()

    stored = json.loads(project_config_path.read_text(encoding="utf-8"))
    assert stored == {"default_model": "gpt-project"}
    assert project_manager.default_model() == "gpt-project"
