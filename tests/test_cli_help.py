import typer
import pytest
from typer.main import get_command

from novelpromptcli.cli import app, help_command


def _make_context() -> typer.Context:
    command = get_command(app)
    ctx = typer.Context(command, info_name="novel")
    ctx.obj = object()
    return ctx


def test_help_command_displays_root_help(capsys: pytest.CaptureFixture[str]) -> None:
    ctx = _make_context()
    help_command(ctx, topic=None)
    captured = capsys.readouterr()
    assert "Usage:" in captured.out
    assert "Commands" in captured.out


def test_help_command_for_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    ctx = _make_context()
    help_command(ctx, topic="run")
    captured = capsys.readouterr()
    assert "Template identifier to execute" in captured.out


def test_help_command_unknown_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    ctx = _make_context()
    with pytest.raises(typer.Exit) as exc:
        help_command(ctx, topic="unknown")
    assert exc.value.exit_code == 1
    captured = capsys.readouterr()
    assert "Unknown command" in captured.err
