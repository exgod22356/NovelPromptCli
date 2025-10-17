from novelpromptcli.renderer import render_prompt
from novelpromptcli.templates import TemplateDefinition, TemplateParameter, TemplateParameterType


def test_render_prompt_basic():
    template = TemplateDefinition(
        id="scene",
        prompt="Hero {{ protagonist }} faces {{ challenge }}",
        parameters={
            "protagonist": TemplateParameter(type=TemplateParameterType.STRING, required=True),
            "challenge": TemplateParameter(type=TemplateParameterType.STRING, required=True),
        },
    )
    output = render_prompt(
        template,
        {"protagonist": "李明", "challenge": "午夜迷宫"},
    )
    assert "李明" in output
    assert "午夜迷宫" in output


def test_render_prompt_sanitises_placeholders():
    template = TemplateDefinition(
        id="scene",
        prompt="{{ text }}",
        parameters={"text": TemplateParameter(type=TemplateParameterType.STRING, required=True)},
    )
    result = render_prompt(template, {"text": "danger {{injection}}"})
    assert "{{injection}}" not in result
    assert "{ {injection} }" in result
