"""Interactive REPL utilities for NovelPromptCli."""

from __future__ import annotations

import shlex
from typing import Callable, Iterable, List, Optional, Sequence, TYPE_CHECKING

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion

from .config import ConfigManager

if TYPE_CHECKING:  # pragma: no cover
    from .cli import AppState


class NovelPromptCompleter(Completer):
    """Provide command completions for the interactive REPL."""

    def __init__(
        self,
        state: "AppState",
        commands: Sequence[str],
        run_options: Sequence[str],
    ) -> None:
        self.state = state
        self.commands = list(commands)
        self.run_options = list(run_options)

    def get_completions(self, document, complete_event):  # type: ignore[override]
        text = document.text_before_cursor
        tokens = self._tokenize(text)
        if text.endswith(" "):
            tokens.append("")
        position = len(tokens) - 1
        current = document.get_word_before_cursor()
        if current is None:
            current = ""

        suggestions: Iterable[str]
        if position <= 0:
            template_ids = [template.id for template in self.state.template_repo.list_templates()]
            suggestions = [*self.commands, *template_ids, "exit", "quit"]
        else:
            first = tokens[0] if tokens else ""
            suggestions = self._suggestions_for(first, tokens, position)

        prefix = current
        start_position = -len(prefix)
        for item in suggestions:
            if not prefix or item.startswith(prefix):
                yield Completion(item, start_position=start_position)

    def _tokenize(self, text: str) -> List[str]:
        try:
            return shlex.split(text)
        except ValueError:
            return text.strip().split()

    def _suggestions_for(self, command: str, tokens: List[str], position: int) -> Iterable[str]:
        templates = self.state.template_repo.list_templates()
        template_ids = [template.id for template in templates]
        # 如果第一个 token 是模板 id 或 alias 且第二个 token是 --，只补全该模板参数
        template = None
        if command in template_ids:
            template = next((t for t in templates if t.id == command), None)
        else:
            # 检查 alias
            alias_cmd = None
            if self.state.project_aliases:
                alias_cmd = self.state.project_aliases.resolve(command)
            if not alias_cmd and self.state.global_aliases:
                alias_cmd = self.state.global_aliases.resolve(command)
            # alias 映射到模板 id
            if alias_cmd and alias_cmd:
                # 取第一个参数作为模板 id
                alias_template_id = alias_cmd[0]
                template = next((t for t in templates if t.id == alias_template_id), None)
        if template:
            # 如果第二个 token是--或--开头，补全参数
            if position == 1 and (tokens[1] == "" or tokens[1].startswith("--")):
                return [f"--{name}" for name in template.parameters.keys()]
            # 支持 run 选项补全
            if position > 1 and tokens[position].startswith("--"):
                return [f"--{name}" for name in template.parameters.keys()]
        parameter_options = {
            f"--{name}" for template in templates for name in template.parameters.keys()
        }
        if command == "run":
            return sorted({*self.run_options, *template_ids, *parameter_options})
        if command in {"show-template", "edit-template", "remove-template"}:
            return template_ids
        if command == "config":
            if position == 1:
                return ["show", "set"]
            if position == 2 and len(tokens) > 1 and tokens[1] == "set":
                return sorted(ConfigManager.allowed_keys())
        if command == "logs":
            return ["--date", "--recent", "--raw"]
        if command == "save":
            return ["--file", "--format"]
        if command == "completion":
            return ["install-shell"]
        return self.commands


def normalize_repl_args(
    args: List[str],
    state: "AppState",
    commands: Sequence[str],
) -> List[str]:
    """Convert shorthand template invocations into full run commands."""

    if not args:
        return args

    first = args[0]
    if first in commands or first in {"exit", "quit", "help"}:
        return args

    template_path = state.template_repo.path_for(first)
    if template_path.exists():
        return ["run", first, *args[1:]]

    return args


def run_repl(
    state: "AppState",
    executor: Callable[[List[str]], None],
    commands: Sequence[str],
    run_options: Sequence[str],
    recognizer: Optional[Callable[[List[str]], bool]] = None,
    fallback: Optional[Callable[[str], None]] = None,
    prompt_template: str = "{label}novel> ",
) -> None:
    """Launch an interactive prompt session."""

    label = state.project.id if state.project else "global"
    prompt = prompt_template.format(label=f"({label}) ") if prompt_template else "novel> "
    session = PromptSession(message=prompt)
    completer = NovelPromptCompleter(state, commands=commands, run_options=run_options)

    while True:
        try:
            line = session.prompt(completer=completer, complete_in_thread=True)
        except KeyboardInterrupt:
            state.console.print("^C", style="dim")
            continue
        except EOFError:
            state.console.print()
            break

        command = line.strip()
        if not command:
            continue
        if command in {"exit", "quit"}:
            break

        if command.startswith("/"):
            if fallback is None:
                state.console.print(
                    "[yellow]Conversation handler unavailable; please use CLI commands.[/yellow]"
                )
                continue
            message = command[1:].lstrip()
            if not message:
                state.console.print(
                    "[yellow]Conversation input must include text after '/'.[/yellow]"
                )
                continue
            fallback(message)
            continue

        try:
            args = shlex.split(command)
        except ValueError as exc:
            state.console.print(f"[red]Parse error: {exc}[/red]")
            continue

        try:
            args = normalize_repl_args(args, state, commands)
            if recognizer is not None and not recognizer(args):
                state.console.print(
                    f"[yellow]Unrecognized command: {command}. Prefix prompts with '/' for chat.[/yellow]"
                )
                continue
            executor(args)
        except SystemExit as exc:  # commands may raise SystemExit when failing
            if exc.code not in (None, 0):
                state.console.print(f"[red]Command exited with status {exc.code}[/red]")
        except Exception as exc:  # pragma: no cover - defensive, surfaced to user
            state.console.print(f"[red]Error: {exc}[/red]")