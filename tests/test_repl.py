from typing import List

from novelpromptcli.repl import normalize_repl_args


class DummyPath:
    def __init__(self, exists: bool) -> None:
        self._exists = exists

    def exists(self) -> bool:
        return self._exists


class DummyRepo:
    def __init__(self, templates: List[str]) -> None:
        self.templates = set(templates)

    def path_for(self, template_id: str) -> DummyPath:
        return DummyPath(template_id in self.templates)


class DummyState:
    def __init__(self, templates: List[str]) -> None:
        self.template_repo = DummyRepo(templates)


def test_normalize_repl_args_converts_template_to_run():
    state = DummyState(["scene_expand"])
    result = normalize_repl_args([
        "scene_expand",
        "--protagonist",
        "李明",
        "--plot",
        "图书馆的争执",
    ], state, ["run", "list-templates"])
    assert result[0:2] == ["run", "scene_expand"]
    assert result[2:] == ["--protagonist", "李明", "--plot", "图书馆的争执"]


def test_normalize_repl_args_leaves_commands_intact():
    state = DummyState(["scene_expand"])
    result = normalize_repl_args(["run", "scene_expand"], state, ["run", "list-templates"])
    assert result == ["run", "scene_expand"]


def test_normalize_repl_args_ignores_unknown_words():
    state = DummyState(["scene_expand"])
    result = normalize_repl_args(["unknown", "value"], state, ["run", "list-templates"])
    assert result == ["unknown", "value"]
