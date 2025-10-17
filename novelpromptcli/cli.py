"""Command-line interface entrypoint for NovelPromptCli."""

from __future__ import annotations

import json
import logging
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import typer
from typer.main import get_command
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table
from rich.text import Text

from . import __version__
from .aliases import AliasStore, AliasStoreError
from .config import ConfigManager
from .logging_utils import (
    LogEntry,
    append_log_entry,
    configure_logging,
    purge_expired_logs,
    read_log_file,
    tail_logs,
)
from .openai_client import APIError, OpenAIClient, infer_mode
from .project import ProjectContext, ProjectManager
from .renderer import render_prompt
from .session import SessionState
from .storage import save_text
from .templates import (
    MissingParameterError,
    ParameterValidationError,
    TemplateDefinition,
    TemplateParameter,
    TemplateParameterType,
    TemplateRepository,
    TemplateError,
)
from .repl import run_repl, normalize_repl_args
from .variables import VariableStore, VariableStoreError, parse_variable_value


app = typer.Typer(
    help="NovelPromptCli - AI-assisted novel writing companion",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)

config_app = typer.Typer(help="Manage NovelPromptCli configuration")
app.add_typer(config_app, name="config")


@dataclass
class AppState:
    config_manager: ConfigManager
    template_repo: TemplateRepository
    session: SessionState
    logger: logging.Logger
    console: Console
    cwd: Path
    project_manager: ProjectManager
    project: Optional[ProjectContext] = None
    logs_dir: Path = field(default_factory=Path)
    outputs_dir: Path = field(default_factory=Path)
    interactive: bool = False
    last_log_path: Optional[Path] = None
    project_variables: Optional[VariableStore] = None
    global_variables: Optional[VariableStore] = None
    injected_variables: Dict[str, Any] = field(default_factory=dict)
    injected_variable_scope: Dict[str, str] = field(default_factory=dict)
    project_aliases: Optional[AliasStore] = None
    global_aliases: Optional[AliasStore] = None
    last_alias_used: Optional[str] = None
    last_alias_scope: Optional[str] = None
    last_alias_expansion: List[str] = field(default_factory=list)


REPL_COMMANDS = [
    "run",
    "list-templates",
    "add-template",
    "edit-template",
    "remove-template",
    "show-template",
    "config",
    "save",
    "logs",
    "clear",
    "help",
    "completion",
    "set-variable",
    "set-global-variable",
    "unset-variable",
    "unset-global-variable",
    "show-variables",
    "show-global-variables",
    "alias",
    "global-alias",
    "list-aliases",
    "list-global-aliases",
    "remove-alias",
    "remove-global-alias",
    "create-template",
    "create-global-template",
]

RUN_OPTIONS = [
    "--model",
    "--stream",
    "--no-stream",
    "--temperature",
    "--max-tokens",
    "--quiet",
    "--no-log",
]


def _convert_int(value: str, minimum: Optional[int] = None) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:  # pragma: no cover - handled via CLI error messaging
        raise ValueError(f"Expected integer value, received {value!r}") from exc
    if minimum is not None and parsed < minimum:
        raise ValueError(f"Value must be >= {minimum}")
    return parsed


def _convert_bool(value: str) -> bool:
    truthy = {"1", "true", "yes", "y", "on"}
    falsy = {"0", "false", "no", "n", "off"}
    lower = value.strip().lower()
    if lower in truthy:
        return True
    if lower in falsy:
        return False
    raise ValueError(f"Expected boolean value, received {value!r}")


CONFIG_CONVERTERS: Dict[str, Callable[[str], Any]] = {
    "api_key": lambda v: v,
    "api_base": lambda v: v,
    "default_model": lambda v: v,
    "chat_model": lambda v: v,
    "timeout": lambda v: _convert_int(v, minimum=1),
    "templates_dir": lambda v: Path(v).expanduser(),
    "logs_dir": lambda v: Path(v).expanduser(),
    "outputs_dir": lambda v: Path(v).expanduser(),
    "save_full_log": lambda v: _convert_bool(v),
    "log_level": lambda v: v.upper(),
    "stream": lambda v: _convert_bool(v),
    "log_retention_days": lambda v: _convert_int(v, minimum=1),
}


def ensure_state(ctx: typer.Context) -> AppState:
    state = ctx.obj if isinstance(ctx.obj, AppState) else None
    if state is None:
        console = Console()
        cwd = Path.cwd()
        base_config_manager = ConfigManager.load()
        project_manager = ProjectManager()
        project = project_manager.ensure_selected_project(console)
        if project is not None:
            config_manager = ConfigManager.load(project.config_path, parent=base_config_manager)
        else:
            config_manager = base_config_manager

        template_dir = project.templates_dir if project else config_manager.templates_dir(cwd)
        template_repo = TemplateRepository(template_dir)
        logs_dir = project.logs_dir if project else config_manager.logs_dir()
        logger = configure_logging(logs_dir, config_manager.log_level())
        outputs_dir = project.outputs_dir if project else config_manager.outputs_dir(cwd)
        global_variables = VariableStore(base_config_manager.config_dir / "variables.json")
        project_variables = VariableStore(project.variables_path) if project else None
        global_aliases = AliasStore(base_config_manager.config_dir / "global_aliases.json")
        project_aliases = AliasStore(project.aliases_path) if project else None
        if project:
            console.print(
                Text.assemble(
                    ("Project: ", "dim"),
                    (project.id, "bold green"),
                    ("  Directory: ", "dim"),
                    (str(project.root), "cyan"),
                )
            )
        else:
            console.print(Text("Using global configuration (no project)", style="dim"))
        session = SessionState()
        state = AppState(
            config_manager=config_manager,
            template_repo=template_repo,
            session=session,
            logger=logger,
            console=console,
            cwd=cwd,
            project_manager=project_manager,
            project=project,
            logs_dir=logs_dir,
            outputs_dir=outputs_dir,
            project_variables=project_variables,
            global_variables=global_variables,
            project_aliases=project_aliases,
            global_aliases=global_aliases,
        )
        ctx.obj = state
    return state


def parse_dynamic_arguments(args: Tuple[str, ...]) -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    i = 0
    while i < len(args):
        token = args[i]
        if token.startswith("--"):
            key_value = token[2:]
            if "=" in key_value:
                key, value = key_value.split("=", 1)
                params[_normalize_param_key(key)] = value
            else:
                next_value = params_bool = None
                if i + 1 < len(args) and not args[i + 1].startswith("--"):
                    next_value = args[i + 1]
                    i += 1
                else:
                    params_bool = True
                params[_normalize_param_key(key_value)] = params_bool if params_bool is not None else next_value
        else:
            raise ValueError(f"Unexpected argument '{token}'. Use --name value for parameters.")
        i += 1
    return params


def _normalize_param_key(name: str) -> str:
    return name.replace("-", "_")


def prompt_for_parameter(name: str, parameter: TemplateParameter) -> Any:
    label = parameter.desc or name
    if parameter.type == TemplateParameterType.BOOLEAN:
        default = bool(parameter.default) if parameter.default not in (None, "") else False
        return typer.confirm(f"{label}?", default=default)
    if parameter.type == TemplateParameterType.ENUM and parameter.choices:
        choices = ", ".join(str(choice) for choice in parameter.choices)
        prompt = f"{label} ({choices})"
    else:
        prompt = label
    default = parameter.default if parameter.default not in (None, "") else None
    return typer.prompt(prompt, default=default)


def resolve_parameters(
    template: TemplateDefinition,
    provided: Dict[str, Any],
    interactive: bool,
) -> Dict[str, Any]:
    working = dict(provided)
    while True:
        try:
            return template.coerce_parameters(working)
        except MissingParameterError as exc:
            if not interactive:
                raise
            for missing in exc.missing:
                typer.echo(f"Parameter '{missing}' is required.")
                param_meta = template.parameters.get(missing)
                if param_meta is None:
                    working[missing] = typer.prompt(missing)
                else:
                    working[missing] = prompt_for_parameter(missing, param_meta)
        except ParameterValidationError as exc:
            if not interactive:
                raise
            typer.echo(str(exc))
            param_meta = template.parameters.get(exc.parameter)
            if param_meta is None:
                working[exc.parameter] = typer.prompt(exc.parameter)
            else:
                working[exc.parameter] = prompt_for_parameter(exc.parameter, param_meta)


def apply_variable_defaults(
    template: TemplateDefinition,
    provided: Dict[str, Any],
    state: AppState,
) -> Dict[str, Any]:
    """Inject project/global variable defaults for missing template parameters."""

    merged: Dict[str, Any] = dict(provided)
    state.injected_variables.clear()
    state.injected_variable_scope.clear()

    global_vars: Dict[str, Any] = {}
    project_vars: Dict[str, Any] = {}

    if state.global_variables is not None:
        try:
            global_vars = state.global_variables.load()
        except VariableStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")
    if state.project_variables is not None:
        try:
            project_vars = state.project_variables.load()
        except VariableStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")

    for name in template.parameters.keys():
        if name in merged:
            continue
        if name in project_vars:
            merged[name] = project_vars[name]
            state.injected_variables[name] = project_vars[name]
            state.injected_variable_scope[name] = "project"
            if name in global_vars:
                state.console.print(
                    f"[yellow]Variable '{name}' exists in both project and global scope. Using project value.[/yellow]"
                )
            continue
        if name in global_vars:
            merged[name] = global_vars[name]
            state.injected_variables[name] = global_vars[name]
            state.injected_variable_scope[name] = "global"

    return merged


def _registered_commands() -> Dict[str, Any]:
    return get_command(app).commands


def resolve_alias_command(state: AppState, name: str) -> Optional[Tuple[List[str], str]]:
    scopes: List[Tuple[Optional[AliasStore], str]] = []
    if state.project_aliases is not None:
        scopes.append((state.project_aliases, "project"))
    if state.global_aliases is not None:
        scopes.append((state.global_aliases, "global"))

    for store, scope in scopes:
        if store is None:
            continue
        try:
            mapping = store.resolve(name)
        except AliasStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")
            continue
        if mapping is not None:
            return (list(mapping), scope)
    return None


def expand_alias_args(args: List[str], state: AppState) -> List[str]:
    if not args:
        state.last_alias_used = None
        state.last_alias_scope = None
        state.last_alias_expansion = []
        return args

    alias_name = args[0]
    resolved = resolve_alias_command(state, alias_name)
    if resolved is None:
        state.last_alias_used = None
        state.last_alias_scope = None
        state.last_alias_expansion = []
        return args

    tokens, scope = resolved
    state.last_alias_used = alias_name
    state.last_alias_scope = scope
    state.last_alias_expansion = list(tokens)
    return [*tokens, *args[1:]]


def _format_alias_command(tokens: List[str]) -> str:
    return " ".join(tokens)


def _command_description(name: str) -> str:
    commands = _registered_commands()
    command = commands.get(name)
    if command is None:
        return ""
    description = getattr(command, "help", None) or getattr(command, "short_help", None) or ""
    return str(description).strip()


def _ensure_alias_available(state: AppState, name: str, scope: str) -> AliasStore:
    if scope not in {"project", "global"}:
        raise ValueError(f"Unknown alias scope: {scope}")

    store = state.project_aliases if scope == "project" else state.global_aliases
    if store is None:
        state.console.print(f"[red]{scope.title()} alias store unavailable.[/red]")
        raise typer.Exit(code=1)

    commands = _registered_commands()
    if name in commands:
        description = _command_description(name)
        message = description or "Built-in command"
        state.console.print(
            f"[red]Alias '{name}' conflicts with existing command '{name}' ({message}).[/red]"
        )
        raise typer.Exit(code=1)

    try:
        existing = store.resolve(name)
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if existing is not None:
        state.console.print(
            f"[red]Alias '{name}' already exists ({_format_alias_command(existing)}).[/red]"
        )
        raise typer.Exit(code=1)
    return store


def sanitize_template_id(raw: str) -> str:
    text = raw.strip().lower()
    text = text.replace(" ", "-")
    text = re.sub(r"[^0-9a-z._-]", "", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-._")


def collect_template_source(
    state: AppState,
    inline_contents: Sequence[str],
    file_paths: Sequence[Path],
    include_history: bool,
) -> Tuple[str, List[str]]:
    sections: List[str] = []
    summary: List[str] = []

    if include_history and state.session.has_history():
        history_lines = []
        for message in state.session.messages:
            role = message.get("role", "user").upper()
            content = message.get("content", "")
            history_lines.append(f"{role}: {content}")
        if history_lines:
            sections.append("Conversation History:\n" + "\n".join(history_lines))
            summary.append("conversation history")

    for index, item in enumerate(inline_contents, start=1):
        snippet = item.strip()
        if not snippet:
            continue
        sections.append(f"Inline Content #{index}:\n{snippet}")
        summary.append(f"inline snippet #{index}")

    for path in file_paths:
        try:
            payload = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"Failed to read {path}: {exc}") from exc
        sections.append(f"File: {path}\n{payload.strip()}")
        summary.append(f"file {path}")

    combined = "\n\n---\n\n".join(section.strip() for section in sections if section.strip())
    return combined.strip(), summary


def get_template_repository(state: AppState, scope: str) -> TemplateRepository:
    if scope == "project":
        if state.project is None:
            state.console.print("[red]No project selected; use --global to save templates globally.[/red]")
            raise typer.Exit(code=1)
        return state.template_repo
    if scope == "global":
        directory = state.config_manager.templates_dir(state.cwd)
        return TemplateRepository(directory)
    raise ValueError(f"Unknown template scope: {scope}")


def generate_template_proposal(state: AppState, api_key: str, model: str, source_text: str) -> str:
    system_prompt = (
        "You generate NovelPromptCli template JSON. "
        "Return only valid JSON matching the template schema with fields: id, prompt, name, description, "
        "model (optional), parameters (object mapping names to metadata), tags (array), streamable (boolean)."
    )
    user_prompt = (
        "Use the following material to create a template proposal. Identify the core creative genre and extract all possible parameters (at least one). Do not set model unless the test mentions a specific requirement. "
        "Use {{ parameter_name }} syntax in the prompt to reference parameters. "
        "The output must be a single JSON object without markdown fencing.\n\n"
        f"{source_text}"
    )
    try:
        with OpenAIClient(
            api_key=api_key,
            api_base=state.config_manager.api_base(),
            timeout=state.config_manager.timeout(),
        ) as client:
            response = client.generate(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                model=model,
                stream=False,
            )
    except APIError as exc:
        state.console.print(f"[red]Model request failed: {exc}[/red]")
        raise typer.Exit(code=1)

    if hasattr(response, "text"):
        return response.text.strip()
    aggregated = "".join(chunk.text for chunk in response if getattr(chunk, "text", ""))
    return aggregated.strip()


def parse_template_json(raw_text: str) -> TemplateDefinition:
    payload = json.loads(raw_text)
    return TemplateDefinition.model_validate(payload)


def collect_reserved_template_names(state: AppState, repo: TemplateRepository) -> Set[str]:
    reserved: Set[str] = set(name.lower() for name in _registered_commands().keys())

    for store in (state.project_aliases, state.global_aliases):
        if store is None:
            continue
        try:
            reserved.update(name.lower() for name in store.all().keys())
        except AliasStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")

    for template in repo.list_templates():
        reserved.add(template.id.lower())
    return reserved


def find_template_conflicts(
    state: AppState,
    repo: TemplateRepository,
    template_id: str,
) -> Tuple[List[str], Set[str]]:
    messages: List[str] = []
    taken: Set[str] = set()

    commands = _registered_commands()
    if template_id in commands:
        description = _command_description(template_id)
        detail = f" ({description})" if description else ""
        messages.append(f"Conflicts with existing command '{template_id}'{detail}.")
        taken.add(template_id)

    alias_scopes: List[str] = []
    for scope, store in (("project", state.project_aliases), ("global", state.global_aliases)):
        if store is None:
            continue
        try:
            if store.resolve(template_id) is not None:
                alias_scopes.append(scope)
                taken.add(template_id)
        except AliasStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")

    if alias_scopes:
        scope_label = "/".join(alias_scopes)
        messages.append(f"Matches {scope_label} alias '{template_id}'.")

    if repo.path_for(template_id).exists():
        messages.append(f"Template '{template_id}' already exists in {repo.directory}.")
        taken.add(template_id)

    return messages, taken


def suggest_template_identifier(
    state: AppState,
    template: TemplateDefinition,
    reserved: Set[str],
    model: str,
    api_key: str,
) -> Optional[str]:
    reserved_list = ", ".join(sorted(reserved)) or "<none>"
    user_prompt = (
        "The following template metadata lacks a safe identifier. "
        "Suggest a concise snake_case command id that is not in the reserved list. "
        "Respond with the identifier only.\n\n"
        f"Reserved: {reserved_list}\n\nTemplate: {json.dumps(template.model_dump(mode='json'), ensure_ascii=False)}"
    )
    try:
        with OpenAIClient(
            api_key=api_key,
            api_base=state.config_manager.api_base(),
            timeout=state.config_manager.timeout(),
        ) as client:
            response = client.generate(
                [
                    {
                        "role": "system",
                        "content": (
                            "Return only a command identifier token composed of lowercase letters, numbers, or hyphens."
                        ),
                    },
                    {"role": "user", "content": user_prompt},
                ],
                model=model,
                stream=False,
            )
    except APIError as exc:
        state.console.print(f"[red]Unable to request identifier suggestion: {exc}[/red]")
        return None

    raw = response.text.strip() if hasattr(response, "text") else ""
    candidate = sanitize_template_id(raw.split()[0] if raw else "")
    if not candidate:
        return None
    if candidate in reserved:
        suffix = 2
        base = candidate
        while f"{base}-{suffix}" in reserved:
            suffix += 1
        candidate = f"{base}-{suffix}"
    return candidate


def resolve_template_identifier(
    state: AppState,
    template: TemplateDefinition,
    repo: TemplateRepository,
    model: str,
    api_key: str,
) -> str:
    candidate = sanitize_template_id(template.id or "")
    reserved = collect_reserved_template_names(state, repo)

    while True:
        if candidate:
            conflicts, taken = find_template_conflicts(state, repo, candidate)
            reserved.update(taken)
            if not conflicts:
                return candidate
            for message in conflicts:
                state.console.print(f"[red]{message}[/red]")
        else:
            state.console.print("[yellow]Generated template is missing a valid identifier.[/yellow]")

        user_input = typer.prompt(
            "Enter a new template id (leave blank to request a suggestion)",
            default="",
        ).strip()

        if user_input:
            candidate = sanitize_template_id(user_input)
            if not candidate:
                state.console.print("[red]Template id must include letters or numbers.[/red]")
                continue
            continue

        suggestion = suggest_template_identifier(state, template, reserved, model, api_key)
        if suggestion is None:
            state.console.print("[red]Could not obtain a suggestion. Please enter an id manually.[/red]")
            continue
        state.console.print(f"[cyan]Suggested id: {suggestion}[/cyan]")
        candidate = suggestion


def execute_template_creation(
    state: AppState,
    scope: str,
    inline_contents: Sequence[str],
    file_paths: Sequence[Path],
    include_history: bool,
) -> None:
    repo = get_template_repository(state, scope)

    try:
        source_text, summary = collect_template_source(state, inline_contents, file_paths, include_history)
    except RuntimeError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    if not source_text:
        state.console.print(
            "[red]No source material provided. Add --content, --file, or keep conversation history enabled.[/red]"
        )
        raise typer.Exit(code=1)

    if summary:
        state.console.print("[dim]Using sources: " + ", ".join(summary) + "[/dim]")

    model = state.config_manager.default_model()
    if not model:
        state.console.print("[red]Default model not configured. Run 'novel config set default_model <name>'.[/red]")
        raise typer.Exit(code=1)

    api_key = state.config_manager.api_key()
    if not api_key:
        state.console.print(
            "[red]API key missing. Set NOVELPROMPT_API_KEY or configure via 'novel config set api_key'.[/red]"
        )
        raise typer.Exit(code=1)

    attempt = 1
    template: Optional[TemplateDefinition] = None
    while template is None:
        state.console.print(f"[dim]Generating template proposal (attempt {attempt})...[/dim]")
        raw = generate_template_proposal(state, api_key, model, source_text)
        try:
            template = parse_template_json(raw)
        except (json.JSONDecodeError, ValidationError) as exc:
            state.console.print(f"[red]Model response invalid: {exc}[/red]")
            if not typer.confirm("Retry generation?", default=True):
                raise typer.Exit(code=1)
            attempt += 1
            continue

    state.console.print("[bold]Generated template proposal:[/bold]")
    state.console.print_json(data=template.model_dump(mode="json"))

    final_id = resolve_template_identifier(state, template, repo, model, api_key)
    template = template.model_copy(update={"id": final_id})

    try:
        path = repo.save(template)
    except FileExistsError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    state.console.print(f"[green]Template saved to {path}[/green]")
    state.console.print("[dim]You can edit the JSON file for further refinements.[/dim]")


def is_known_cli_invocation(state: AppState, args: List[str]) -> bool:
    if not args:
        return False
    command_name = args[0]
    if command_name in _registered_commands():
        return True
    if resolve_alias_command(state, command_name) is not None:
        return True
    template_path = state.template_repo.path_for(command_name)
    if template_path.exists():
        return True
    return False


def handle_conversation_input(state: AppState, text: str) -> None:
    stripped = text.strip()
    if not stripped:
        return

    model = state.config_manager.chat_model() or state.config_manager.default_model()
    if not model:
        state.console.print(
            "[red]Chat model not configured. Set chat_model or default_model before chatting.[/red]"
        )
        return

    api_key = state.config_manager.api_key()
    if not api_key:
        state.console.print(
            "[red]API key missing. Set NOVELPROMPT_API_KEY or use 'novel config set api_key'.[/red]"
        )
        return

    messages = build_chat_messages(state.session, stripped, keep_history=True)
    api_request_payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
    }

    try:
        with OpenAIClient(
            api_key=api_key,
            api_base=state.config_manager.api_base(),
            timeout=state.config_manager.timeout(),
        ) as client:
            response = client.generate(messages, model=model, stream=False)
    except APIError as exc:
        state.console.print(f"[red]Chat request failed: {exc}[/red]")
        return

    if hasattr(response, "text"):
        output_text = response.text
    else:
        output_text = "".join(chunk.text for chunk in response if getattr(chunk, "text", ""))

    state.session.add_user_message(stripped)
    state.session.add_assistant_message(output_text)
    state.session.update_last_result(
        output=output_text,
        template_id=None,
        parameters={},
        model=model,
    )

    state.console.print(output_text)

    if state.session.log_enabled:
        entry = LogEntry(
            session_id=state.session.session_id,
            command="chat",
            template_id=None,
            parameters={},
            model=model,
            output_preview=preview_text(output_text),
            output_full=output_text,
            user_input=stripped,
            command_args=["/chat"],
            api_request=api_request_payload,
            api_response=getattr(response, "raw", None),
        )
        log_path = append_log_entry(
            entry,
            log_dir=state.logs_dir,
            save_full=state.config_manager.save_full_log(),
        )
        state.last_log_path = log_path
        purge_expired_logs(state.logs_dir, state.config_manager.log_retention_days())

def build_chat_messages(session: SessionState, prompt_text: str, keep_history: bool) -> List[Dict[str, str]]:
    history = list(session.messages) if keep_history else []
    history.append({"role": "user", "content": prompt_text})
    return history


def compose_completion_prompt(session: SessionState, prompt_text: str, keep_history: bool) -> str:
    blocks: List[str] = []
    if keep_history:
        for message in session.messages:
            role = message.get("role", "user").upper()
            content = message.get("content", "")
            blocks.append(f"{role}: {content}")
    blocks.append(f"USER: {prompt_text}")
    return "\n\n".join(blocks)


def preview_text(text: str, limit: int = 200) -> str:
    collapsed = " ".join(text.strip().split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3] + "..."


def execute_cli(args: List[str], state: AppState) -> None:
    expanded = expand_alias_args(args, state)
    normalized = normalize_repl_args(expanded, state, REPL_COMMANDS)
    app(normalized, standalone_mode=False, obj=state)


@app.callback()
def cli_root(ctx: typer.Context, version: bool = typer.Option(False, "--version", help="Show version information.")) -> None:
    ensure_state(ctx)
    if version:
        typer.echo(f"NovelPromptCli v{__version__}")
        raise typer.Exit()


def template_param_autocomplete(ctx: typer.Context, args: List[str], incomplete: str):
    """
    自动补全当前模板的参数名（如 --source_text），用于 run 命令。
    """
    # 获取 template_id
    template_id = None
    # 尝试从 args 或 ctx 找到 template_id
    if args:
        for arg in args:
            if not arg.startswith("--"):
                template_id = arg
                break
    if not template_id and ctx.params.get("template_id"):
        template_id = ctx.params["template_id"]
    # 获取 state
    state = ctx.obj if hasattr(ctx, "obj") else None
    if not state or not template_id:
        return []
    # 获取模板参数
    try:
        template = state.template_repo.get(template_id)
        param_names = list(template.parameters.keys())
    except Exception:
        return []
    # 返回补全项（--参数名）
    return [f"--{name}" for name in param_names if f"--{name}".startswith(incomplete)]

@app.command(
    "run",
    context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
)
def run_command(
    ctx: typer.Context,
    template_id: str = typer.Argument(..., help="Template identifier to execute."),
    model: Optional[str] = typer.Option(None, "-m", "--model", help="Override model name."),
    stream: Optional[bool] = typer.Option(None, "--stream/--no-stream", help="Force enable or disable streaming."),
    quiet: bool = typer.Option(False, "--quiet", help="Suppress status messages (still prints model response)."),
    no_log: bool = typer.Option(False, "--no-log", help="Skip writing this run to log files."),
    temperature: Optional[float] = typer.Option(None, "--temperature", help="Sampling temperature."),
    max_tokens: Optional[int] = typer.Option(None, "--max-tokens", min=1, help="Maximum tokens in the completion."),
    param_autocomplete: Optional[str] = typer.Option(None, "--", help="Template parameter completion.", autocompletion=template_param_autocomplete),
) -> None:
    state = ensure_state(ctx)
    try:
        template = state.template_repo.get(template_id)
    except FileNotFoundError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    except TemplateError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    try:
        extra_params = parse_dynamic_arguments(ctx.args)
    except ValueError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    extra_params = apply_variable_defaults(template, extra_params, state)

    try:
        parameters = resolve_parameters(template, extra_params, interactive=state.interactive)
    except MissingParameterError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    except ParameterValidationError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    prompt_text = render_prompt(template, parameters)
    selected_model = model or template.model or state.config_manager.default_model()
    if not selected_model:
        state.console.print("[red]Model is not configured. Use --model or config set default_model <name>.[/red]")
        raise typer.Exit(code=1)

    api_key = state.config_manager.api_key()
    if not api_key:
        state.console.print(
            "[red]API key missing. Set NOVELPROMPT_API_KEY or configure via 'config set api_key <key>'.[/red]"
        )
        raise typer.Exit(code=1)

    api_base = state.config_manager.api_base()
    request_timeout = state.config_manager.timeout()
    mode = infer_mode(selected_model)
    keep_history = state.interactive
    should_stream = stream if stream is not None else bool(template.streamable)

    if not quiet:
        state.console.print(
            Text.assemble(
                ("Model: ", "dim"),
                (selected_model, "bold cyan"),
                ("  Endpoint: ", "dim"),
                (api_base, "magenta"),
            )
        )

    api_request_payload: Optional[Dict[str, Any]] = None
    api_response_raw: Optional[Any] = None
    api_stream_chunks: List[Dict[str, Any]] = []

    try:
        with OpenAIClient(api_key=api_key, api_base=api_base, timeout=request_timeout) as client:
            if mode == "chat":
                messages = build_chat_messages(state.session, prompt_text, keep_history)
                api_request_payload = {"model": selected_model, "messages": messages}
                if temperature is not None:
                    api_request_payload["temperature"] = temperature
                if max_tokens is not None:
                    api_request_payload["max_tokens"] = max_tokens
                if should_stream:
                    api_request_payload["stream"] = True

                if should_stream:
                    output_parts: List[str] = []
                    stream_iter = client.generate(
                        messages,
                        model=selected_model,
                        stream=True,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    for chunk in stream_iter:
                        if chunk.text:
                            output_parts.append(chunk.text)
                            if not quiet:
                                state.console.print(chunk.text, end="")
                        if chunk.raw is not None:
                            api_stream_chunks.append(chunk.raw)
                    if not quiet:
                        state.console.print()
                    output_text = "".join(output_parts)
                else:
                    response = client.generate(
                        messages,
                        model=selected_model,
                        stream=False,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    output_text = response.text
                    api_response_raw = response.raw
                    if not quiet:
                        state.console.print(output_text)
            else:
                completion_prompt = compose_completion_prompt(state.session, prompt_text, keep_history)
                api_request_payload = {"model": selected_model, "prompt": completion_prompt}
                if temperature is not None:
                    api_request_payload["temperature"] = temperature
                if max_tokens is not None:
                    api_request_payload["max_tokens"] = max_tokens
                if should_stream:
                    api_request_payload["stream"] = True

                if should_stream:
                    output_parts = []
                    stream_iter = client.generate_completion(
                        completion_prompt,
                        model=selected_model,
                        stream=True,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    for chunk in stream_iter:
                        if chunk.text:
                            output_parts.append(chunk.text)
                            if not quiet:
                                state.console.print(chunk.text, end="")
                        if chunk.raw is not None:
                            api_stream_chunks.append(chunk.raw)
                    if not quiet:
                        state.console.print()
                    output_text = "".join(output_parts)
                else:
                    response = client.generate_completion(
                        completion_prompt,
                        model=selected_model,
                        stream=False,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    output_text = response.text
                    api_response_raw = response.raw
                    if not quiet:
                        state.console.print(output_text)
    except APIError as exc:
        state.console.print(f"[red]API error: {exc}[/red]")
        raise typer.Exit(code=1)

    # Update session context
    state.session.add_user_message(prompt_text)
    state.session.add_assistant_message(output_text)
    state.session.update_last_result(
        output=output_text,
        template_id=template.id,
        parameters=parameters,
        model=selected_model,
    )

    # Write structured log entry
    if not no_log and state.session.log_enabled:
        command_name = (ctx.command_path.split()[-1] if (ctx.command_path or "").strip() else "run")
        entry = LogEntry(
            session_id=state.session.session_id,
            command="run",
            template_id=template.id,
            parameters=parameters,
            model=selected_model,
            output_preview=preview_text(output_text),
            output_full=output_text,
            user_input=prompt_text,
            command_args=[command_name, template_id, *ctx.args],
            api_request=api_request_payload,
            api_response=api_response_raw,
            api_stream=api_stream_chunks or None,
        )
        log_path = append_log_entry(
            entry,
            log_dir=state.logs_dir,
            save_full=state.config_manager.save_full_log(),
        )
        state.last_log_path = log_path
        if not quiet:
            state.console.print(Text(f"Logged to {log_path}", style="dim"))
        purge_expired_logs(state.logs_dir, state.config_manager.log_retention_days())


@app.command("list-templates")
def list_templates(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    templates = state.template_repo.list_templates()
    if not templates:
        state.console.print("[yellow]No templates found. Add one with add-template.[/yellow]")
        return
    table = Table(title="Available Templates", header_style="bold magenta")
    table.add_column("ID")
    table.add_column("Name")
    table.add_column("Description")
    table.add_column("Model")
    for template in templates:
        table.add_row(
            template.id,
            template.name or "-",
            template.description or "-",
            template.model or "-",
        )
    state.console.print(table)
    state.console.print(Text(f"Directory: {state.template_repo.directory}", style="dim"))


@app.command("show-template")
def show_template(ctx: typer.Context, template_id: str = typer.Argument(..., help="Template ID")) -> None:
    state = ensure_state(ctx)
    try:
        data = state.template_repo.show(template_id)
    except FileNotFoundError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.console.print_json(data=data)


@app.command("add-template")
def add_template(
    ctx: typer.Context,
    file: Path = typer.Argument(..., exists=True, readable=True, help="Path to template JSON file."),
    overwrite: bool = typer.Option(False, "--overwrite/--no-overwrite", help="Overwrite if template exists."),
) -> None:
    state = ensure_state(ctx)
    try:
        target = state.template_repo.add_from_file(file, overwrite=overwrite)
    except (FileNotFoundError, TemplateError, json.JSONDecodeError, ValidationError) as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.console.print(f"[green]Template saved to {target}[/green]")


@app.command("edit-template")
def edit_template(ctx: typer.Context, template_id: str = typer.Argument(...)) -> None:
    state = ensure_state(ctx)
    path = state.template_repo.path_for(template_id)
    if not path.exists():
        state.console.print(f"[red]Template '{template_id}' not found at {path}[/red]")
        raise typer.Exit(code=1)
    typer.launch(str(path))


@app.command("remove-template")
def remove_template(
    ctx: typer.Context,
    template_id: str = typer.Argument(...),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm deletion without prompt."),
) -> None:
    state = ensure_state(ctx)
    if not yes and not typer.confirm(f"Delete template '{template_id}'?"):
        raise typer.Exit()
    try:
        path = state.template_repo.remove(template_id)
    except FileNotFoundError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.console.print(f"[green]Removed {path}[/green]")


@app.command("save")
def save_output(
    ctx: typer.Context,
    file: Optional[str] = typer.Option(None, "--file", help="Filename (without extension unless providing full)."),
    format: str = typer.Option("md", "--format", case_sensitive=False, help="Output format: md or txt."),
) -> None:
    state = ensure_state(ctx)
    if not state.session.last_output:
        state.console.print("[yellow]No generated text to save yet. Run a template first.[/yellow]")
        raise typer.Exit(code=1)
    extension = format.lower()
    if extension not in {"md", "txt"}:
        state.console.print("[red]Unsupported format. Choose md or txt.[/red]")
        raise typer.Exit(code=1)
    directory = state.outputs_dir
    path = save_text(state.session.last_output, directory=directory, filename=file, extension=extension)
    state.console.print(f"[green]Saved to {path}[/green]")


@app.command("logs")
def show_logs(
    ctx: typer.Context,
    date: Optional[str] = typer.Option(None, "--date", help="Select log file by YYYY-MM-DD."),
    recent: Optional[int] = typer.Option(20, "--recent", help="Show recent N entries across log files."),
    raw: bool = typer.Option(False, "--raw", help="Print raw JSON entries."),
) -> None:
    state = ensure_state(ctx)
    log_dir = state.logs_dir
    if date:
        path = log_dir / f"{date}.log"
        entries = read_log_file(path)
        if not entries:
            state.console.print(f"[yellow]No entries for {date} (looked in {path}).[/yellow]")
            return
    else:
        if recent is None:
            state.console.print(f"Log directory: {log_dir}")
            state.console.print("Use --date YYYY-MM-DD or --recent N to display entries.")
            return
        entries = tail_logs(log_dir, recent)
        if not entries:
            state.console.print("[yellow]No log entries found yet.[/yellow]")
            return
    if raw:
        for entry in entries:
            state.console.print_json(data=entry)
        return
    table = Table(title="Log Entries", header_style="bold blue")
    table.add_column("Timestamp")
    table.add_column("Command")
    table.add_column("Template")
    table.add_column("Model")
    table.add_column("Preview")
    for entry in entries:
        table.add_row(
            entry.get("timestamp", "-"),
            entry.get("command", "-"),
            entry.get("template_id", "-"),
            entry.get("model", "-"),
            preview_text(entry.get("output_preview", "")),
        )
    state.console.print(table)


@app.command("set-variable")
def set_project_variable(ctx: typer.Context, key: str, value: str = typer.Argument(..., help="JSON or string value.")) -> None:
    state = ensure_state(ctx)
    if state.project_variables is None:
        state.console.print("[red]No project scope active. Use set-global-variable instead.[/red]")
        raise typer.Exit(code=1)
    parsed = parse_variable_value(value)
    try:
        state.project_variables.set(key, parsed)
    except VariableStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if state.global_variables is not None:
        try:
            if state.global_variables.exists(key):
                state.console.print(
                    f"[yellow]Variable '{key}' also exists globally. Project scope will override.[/yellow]"
                )
        except VariableStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")
    state.console.print(f"[green]Set project variable '{key}'.[/green]")


@app.command("set-global-variable")
def set_global_variable(ctx: typer.Context, key: str, value: str = typer.Argument(..., help="JSON or string value.")) -> None:
    state = ensure_state(ctx)
    if state.global_variables is None:
        state.console.print("[red]Global variable store unavailable.[/red]")
        raise typer.Exit(code=1)
    parsed = parse_variable_value(value)
    try:
        state.global_variables.set(key, parsed)
    except VariableStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if state.project_variables is not None:
        try:
            if state.project_variables.exists(key):
                state.console.print(
                    f"[yellow]Variable '{key}' also exists in project scope. Project value takes precedence.[/yellow]"
                )
        except VariableStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")
    state.console.print(f"[green]Set global variable '{key}'.[/green]")


@app.command("unset-variable")
def unset_project_variable(ctx: typer.Context, key: str) -> None:
    state = ensure_state(ctx)
    if state.project_variables is None:
        state.console.print("[red]No project scope active.[/red]")
        raise typer.Exit(code=1)
    try:
        state.project_variables.unset(key)
    except VariableStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.console.print(f"[green]Removed project variable '{key}'.[/green]")


@app.command("unset-global-variable")
def unset_global_variable(ctx: typer.Context, key: str) -> None:
    state = ensure_state(ctx)
    if state.global_variables is None:
        state.console.print("[red]Global variable store unavailable.[/red]")
        raise typer.Exit(code=1)
    try:
        state.global_variables.unset(key)
    except VariableStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.console.print(f"[green]Removed global variable '{key}'.[/green]")


@app.command("show-variables")
def show_project_variables(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    if state.project_variables is None:
        state.console.print("[yellow]No project selected. Use show-global-variables instead.[/yellow]")
        return
    try:
        payload = state.project_variables.load()
    except VariableStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if not payload:
        state.console.print("[yellow]No project variables defined.[/yellow]")
        return
    state.console.print_json(data=payload)


@app.command("show-global-variables")
def show_global_variables(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    if state.global_variables is None:
        state.console.print("[red]Global variable store unavailable.[/red]")
        raise typer.Exit(code=1)
    try:
        payload = state.global_variables.load()
    except VariableStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if not payload:
        state.console.print("[yellow]No global variables defined.[/yellow]")
        return
    state.console.print_json(data=payload)


@app.command("alias")
def create_project_alias(
    ctx: typer.Context,
    name: str,
    command: List[str] = typer.Argument(..., metavar="COMMAND", help="Command sequence to execute."),
) -> None:
    state = ensure_state(ctx)
    if not command:
        state.console.print("[red]Alias command cannot be empty.[/red]")
        raise typer.Exit(code=1)
    store = _ensure_alias_available(state, name, scope="project")
    try:
        store.set(name, list(command))
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if state.global_aliases is not None:
        try:
            if state.global_aliases.resolve(name):
                state.console.print(
                    f"[yellow]Global alias '{name}' exists; project alias will override.[/yellow]"
                )
        except AliasStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")
    state.console.print(
        f"[green]Alias '{name}' created -> {_format_alias_command(list(command))}[/green]"
    )


@app.command("global-alias")
def create_global_alias(
    ctx: typer.Context,
    name: str,
    command: List[str] = typer.Argument(..., metavar="COMMAND", help="Command sequence to execute."),
) -> None:
    state = ensure_state(ctx)
    if not command:
        state.console.print("[red]Alias command cannot be empty.[/red]")
        raise typer.Exit(code=1)
    store = _ensure_alias_available(state, name, scope="global")
    try:
        store.set(name, list(command))
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if state.project_aliases is not None:
        try:
            if state.project_aliases.resolve(name):
                state.console.print(
                    f"[yellow]Project alias '{name}' exists and will take precedence.[/yellow]"
                )
        except AliasStoreError as exc:
            state.console.print(f"[red]{exc}[/red]")
    state.console.print(
        f"[green]Global alias '{name}' created -> {_format_alias_command(list(command))}[/green]"
    )


@app.command("list-aliases")
def list_project_aliases(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    if state.project_aliases is None:
        state.console.print("[yellow]No project selected. Use list-global-aliases instead.[/yellow]")
        return
    try:
        aliases = state.project_aliases.all()
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if not aliases:
        state.console.print("[yellow]No project aliases defined.[/yellow]")
        return
    table = Table(title="Project Aliases", header_style="bold magenta")
    table.add_column("Name")
    table.add_column("Command")
    for name, tokens in sorted(aliases.items()):
        table.add_row(name, _format_alias_command(tokens))
    state.console.print(table)


@app.command("list-global-aliases")
def list_global_aliases(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    if state.global_aliases is None:
        state.console.print("[red]Global alias store unavailable.[/red]")
        raise typer.Exit(code=1)
    try:
        aliases = state.global_aliases.all()
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if not aliases:
        state.console.print("[yellow]No global aliases defined.[/yellow]")
        return
    table = Table(title="Global Aliases", header_style="bold blue")
    table.add_column("Name")
    table.add_column("Command")
    for name, tokens in sorted(aliases.items()):
        table.add_row(name, _format_alias_command(tokens))
    state.console.print(table)


@app.command("remove-alias")
def remove_project_alias(ctx: typer.Context, name: str) -> None:
    state = ensure_state(ctx)
    if state.project_aliases is None:
        state.console.print("[yellow]No project selected.[/yellow]")
        raise typer.Exit(code=1)
    try:
        aliases = state.project_aliases.all()
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if name not in aliases:
        state.console.print(f"[yellow]Project alias '{name}' not found.[/yellow]")
        raise typer.Exit(code=1)
    try:
        state.project_aliases.remove(name)
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.console.print(f"[green]Removed project alias '{name}'.[/green]")


@app.command("remove-global-alias")
def remove_global_alias(ctx: typer.Context, name: str) -> None:
    state = ensure_state(ctx)
    if state.global_aliases is None:
        state.console.print("[red]Global alias store unavailable.[/red]")
        raise typer.Exit(code=1)
    try:
        aliases = state.global_aliases.all()
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if name not in aliases:
        state.console.print(f"[yellow]Global alias '{name}' not found.[/yellow]")
        raise typer.Exit(code=1)
    try:
        state.global_aliases.remove(name)
    except AliasStoreError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.console.print(f"[green]Removed global alias '{name}'.[/green]")


@app.command("create-template")
def create_template_command(
    ctx: typer.Context,
    content: List[str] = typer.Option([], "--content", "-c", help="Inline text source for the template."),
    file: List[Path] = typer.Option(
        [],
        "--file",
        "-f",
        help="Attach a file whose contents should influence the template.",
        exists=True,
        readable=True,
        resolve_path=True,
    ),
    use_history: bool = typer.Option(True, "--history/--no-history", help="Include current conversation history."),
    project_scope: bool = typer.Option(False, "--project", help="Force saving to the current project."),
    global_scope: bool = typer.Option(False, "--global", help="Save to the global templates directory."),
) -> None:
    state = ensure_state(ctx)
    if project_scope and global_scope:
        state.console.print("[red]Choose either --project or --global, not both.[/red]")
        raise typer.Exit(code=1)

    if project_scope:
        scope = "project"
    elif global_scope:
        scope = "global"
    else:
        scope = "project" if state.project is not None else "global"

    if scope == "project" and state.project is None:
        state.console.print("[red]No project selected. Use --global or select a project first.[/red]")
        raise typer.Exit(code=1)

    execute_template_creation(state, scope, content, file, use_history)


@app.command("create-global-template")
def create_global_template_command(
    ctx: typer.Context,
    content: List[str] = typer.Option([], "--content", "-c", help="Inline text source for the template."),
    file: List[Path] = typer.Option(
        [],
        "--file",
        "-f",
        help="Attach a file whose contents should influence the template.",
        exists=True,
        readable=True,
        resolve_path=True,
    ),
    use_history: bool = typer.Option(True, "--history/--no-history", help="Include current conversation history."),
) -> None:
    state = ensure_state(ctx)
    execute_template_creation(state, "global", content, file, use_history)


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    data = state.config_manager.as_display_dict(state.cwd)
    data["active_project"] = state.project.id if state.project else "<global>"
    data["templates_dir"] = str(state.template_repo.directory)
    data["logs_dir"] = str(state.logs_dir)
    data["outputs_dir"] = str(state.outputs_dir)
    table = Table(title="Configuration", header_style="bold green")
    table.add_column("Key")
    table.add_column("Value")
    for key, value in data.items():
        table.add_row(key, str(value))
    state.console.print(table)


@config_app.command("set")
def config_set(ctx: typer.Context, key: str, value: str) -> None:
    state = ensure_state(ctx)
    converter = CONFIG_CONVERTERS.get(key)
    if converter is None:
        state.console.print(f"[red]Unknown config key '{key}'.[/red]")
        available = ", ".join(sorted(CONFIG_CONVERTERS))
        state.console.print(f"Available: {available}")
        raise typer.Exit(code=1)
    try:
        converted = converter(value)
    except ValueError as exc:
        state.console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    state.config_manager.update_key(key, converted)
    state.config_manager.save()

    # reinitialize components impacted by config changes
    if key in {"templates_dir", "logs_dir", "outputs_dir"}:
        ctx.obj = None
        state = ensure_state(ctx)
    elif key == "log_level":
        configure_logging(state.logs_dir, state.config_manager.log_level())

    state.console.print(f"[green]Updated {key}[/green]")


@app.command("clear")
def clear_session(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    state.session.clear()
    state.console.print("[green]Session context cleared.[/green]")


@app.command("interactive")
def interactive_mode(ctx: typer.Context) -> None:
    state = ensure_state(ctx)
    state.interactive = True
    state.console.print(
        Text(
            "Entering interactive mode. Type 'help' for assistance, 'exit' to quit.",
            style="bold cyan",
        )
    )

    def executor(args: List[str]) -> None:
        execute_cli(args, state)

    try:
        run_repl(
            state,
            executor,
            REPL_COMMANDS,
            RUN_OPTIONS,
            recognizer=lambda tokens: is_known_cli_invocation(state, tokens),
            fallback=lambda text: handle_conversation_input(state, text),
        )
    finally:
        state.interactive = False
        state.console.print(Text("Leaving interactive mode.", style="dim"))


@app.command("completion")
def completion_command(subcommand: str = typer.Argument(..., metavar="install-shell")) -> None:
    if subcommand != "install-shell":
        typer.echo("Only 'install-shell' is supported.")
        raise typer.Exit(code=1)
    typer.echo(
        "Shell completion scripts are not required. Use the built-in REPL for command autocomplete."
    )


@app.command("help")
def help_command(
    ctx: typer.Context,
    topic: Optional[str] = typer.Argument(None, help="Command to show help for."),
) -> None:
    command = get_command(app)
    info_name = ctx.info_name or command.name or "novel"
    console = Console()

    with command.make_context(info_name, [], resilient_parsing=True, obj=ctx.obj) as root_ctx:
        if topic is None:
            # Show a summary table of all commands
            table = Table(title="NovelPromptCli Commands", header_style="bold magenta")
            table.add_column("Command", style="cyan", no_wrap=True)
            table.add_column("Description", style="white")
            help_texts = {
                "run": "Execute a template with parameters and generate output.",
                "list-templates": "List all available templates.",
                "show-template": "Show details of a specific template.",
                "add-template": "Add a template from a JSON file.",
                "edit-template": "Edit a template JSON file in your editor.",
                "remove-template": "Delete a template from the repository.",
                "save": "Save the last generated output to a file.",
                "logs": "Show recent or specific log entries.",
                "set-variable": "Set a project-scoped variable.",
                "set-global-variable": "Set a global variable.",
                "unset-variable": "Remove a project-scoped variable.",
                "unset-global-variable": "Remove a global variable.",
                "show-variables": "Show all project-scoped variables.",
                "show-global-variables": "Show all global variables.",
                "alias": "Create a project-scoped command alias.",
                "global-alias": "Create a global command alias.",
                "list-aliases": "List all project-scoped aliases.",
                "list-global-aliases": "List all global aliases.",
                "remove-alias": "Remove a project-scoped alias.",
                "remove-global-alias": "Remove a global alias.",
                "create-template": "Generate a new template from content or files.",
                "create-global-template": "Generate a new global template from content or files.",
                "clear": "Clear the current session context.",
                "interactive": "Enter interactive REPL mode.",
                "completion": "Show shell completion instructions.",
                "help": "Show help for commands.",
                "config": "Manage NovelPromptCli configuration.",
            }
            for name, cmd in command.commands.items():
                desc = help_texts.get(name, getattr(cmd, "help", None) or getattr(cmd, "short_help", None) or "")
                table.add_row(name, desc.strip())
            console.print(table)
            console.print(Text("Use 'novel help <command>' for details on a specific command.", style="dim"))
            return

        target = command.get_command(root_ctx, topic)
        if target is None:
            console.print(f"[red]Unknown command '{topic}'.[/red]")
            raise typer.Exit(code=1)

        with target.make_context(topic, [], resilient_parsing=True, parent=root_ctx) as sub_ctx:
            # Show detailed help for the specific command
            help_text = target.get_help(sub_ctx)
            console.print(Text(f"Help for [bold cyan]{topic}[/bold cyan]:", style="bold green"))
            console.print(Text(help_text, style="white"))
            # Optionally, show usage examples if present in the help text
            if "Example" in help_text or "Examples" in help_text:
                console.print(Text("[dim]See above for usage examples.[/dim]"))


def main() -> None:
    """Entry point for console scripts."""

    app()


if __name__ == "__main__":  # pragma: no cover
    main()
