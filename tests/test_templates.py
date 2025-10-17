import json

import pytest

from novelpromptcli.templates import (
    MissingParameterError,
    ParameterValidationError,
    TemplateDefinition,
    TemplateParameter,
    TemplateParameterType,
    TemplateRepository,
)


def make_template() -> TemplateDefinition:
    return TemplateDefinition(
        id="scene",
        prompt="Hello {{ protagonist }} in {{ setting }}",
        parameters={
            "protagonist": TemplateParameter(type=TemplateParameterType.STRING, required=True),
            "setting": TemplateParameter(type=TemplateParameterType.STRING, default="library"),
            "length": TemplateParameter(type=TemplateParameterType.NUMBER, default=300),
            "include_notes": TemplateParameter(type=TemplateParameterType.BOOLEAN, default=False),
            "tone": TemplateParameter(
                type=TemplateParameterType.ENUM,
                choices=["calm", "dramatic"],
                default="calm",
            ),
        },
    )


def test_missing_required_parameter_raises():
    template = make_template()
    with pytest.raises(MissingParameterError):
        template.coerce_parameters({})


def test_coerce_parameters_converts_types():
    template = make_template()
    params = template.coerce_parameters(
        {
            "protagonist": "李明",
            "setting": "market",
            "length": "512",
            "include_notes": "true",
            "tone": "dramatic",
        }
    )
    assert params["length"] == 512
    assert isinstance(params["length"], int)
    assert params["include_notes"] is True
    assert params["tone"] == "dramatic"


def test_invalid_enum_value():
    template = make_template()
    with pytest.raises(ParameterValidationError):
        template.coerce_parameters({"protagonist": "A", "tone": "mystery"})


def test_template_repository_roundtrip(tmp_path):
    payload = {
        "id": "demo",
        "prompt": "{{ protagonist }}",
        "parameters": {
            "protagonist": {"type": "string", "required": True}
        },
    }
    source_dir = tmp_path / "input"
    source_dir.mkdir()
    source = source_dir / "demo.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    repo = TemplateRepository(tmp_path)
    repo.add_from_file(source)
    templates = repo.list_templates()
    assert len(templates) == 1
    assert templates[0].id == "demo"
    retrieved = repo.get("demo")
    assert retrieved.prompt == "{{ protagonist }}"
