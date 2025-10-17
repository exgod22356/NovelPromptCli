"""Prompt rendering utilities."""

from __future__ import annotations

from typing import Any, Dict

from jinja2 import Environment, StrictUndefined

from .templates import TemplateDefinition


_ENV = Environment(
	autoescape=False,
	trim_blocks=True,
	lstrip_blocks=True,
	undefined=StrictUndefined,
)


def sanitize_value(value: Any) -> Any:
	"""Basic sanitisation to avoid accidental template injection."""

	if isinstance(value, str):
		return value.replace("{{", "{ {").replace("}}", "} }")
	return value


def render_prompt(template: TemplateDefinition, parameters: Dict[str, Any]) -> str:
	"""Render a template prompt using Jinja2."""

	safe_context = {key: sanitize_value(val) for key, val in parameters.items()}
	jinja_template = _ENV.from_string(template.prompt)
	return jinja_template.render(**safe_context)
