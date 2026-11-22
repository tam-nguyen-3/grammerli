"""grammerli CLI: correct text with a local Ollama model, show the diff, accept edits."""

import sys
from pathlib import Path
from typing import Annotated, TextIO

import typer
from rich.console import Console
from rich.prompt import Confirm, Prompt
from rich.text import Text

from grammerli.edits import Edit, apply_edits, extract_edits
from grammerli.llm import DEFAULT_MODEL, LLMError, correct_text

app = typer.Typer(add_completion=False)
ui = Console(stderr=True)  # UI goes to stderr so stdout is just the final text


def _visible(s: str) -> str:
    """Make whitespace-only edits visible in the diff."""
    return s.replace(" ", "␣").replace("\n", "↵\n") if s and not s.strip() else s


def render_diff(original: str, edits: list[Edit]) -> Text:
    t = Text()
    pos = 0
    for n, e in enumerate(edits, 1):
        t.append(original[pos : e.start])
        if e.original:
            t.append(_visible(e.original), style="red strike")
        if e.replacement:
            t.append(_visible(e.replacement), style="bold green")
        t.append(f"[{n}]", style="dim cyan")
        pos = e.end
    t.append(original[pos:])
    return t


def render_edit(original: str, e: Edit, n: int, total: int, ctx: int = 30) -> Text:
    before = original[max(0, e.start - ctx) : e.start].replace("\n", " ")
    after = original[e.end : e.end + ctx].replace("\n", " ")
    t = Text(f"[{n}/{total}] ", style="cyan")
    t.append(("…" if e.start > ctx else "") + before, style="dim")
    t.append(_visible(e.original) or "∅", style="red strike")
    t.append(" → ", style="dim")
    t.append(_visible(e.replacement) or "∅", style="bold green")
    t.append(after + ("…" if e.end + ctx < len(original) else ""), style="dim")
    return t


def _tty_input() -> TextIO | None:
    """Where to read answers from; stdin may be the piped-in text."""
    if sys.stdin.isatty():
        return sys.stdin
    try:
        return open("/dev/tty")
    except OSError:
        return None


def choose_edits(original: str, edits: list[Edit], stream: TextIO) -> list[Edit]:
    choice = Prompt.ask(
        r"Accept: \[a]ll / \[r]eview each / \[n]one",
        choices=["a", "r", "n"], default="a", console=ui, stream=stream,
    )
    if choice == "a":
        return edits
    if choice == "n":
        return []
    accepted = []
    for n, e in enumerate(edits, 1):
        ui.print(render_edit(original, e, n, len(edits)))
        if Confirm.ask("  accept?", default=True, console=ui, stream=stream):
            accepted.append(e)
    return accepted


@app.command()
def main(
    text: Annotated[str | None, typer.Argument(help="Text to check. Omit to use --file or stdin.")] = None,
    file: Annotated[Path | None, typer.Option("-f", "--file", help="Read text from a file.")] = None,
    model: Annotated[str, typer.Option("-m", "--model", help="Ollama model name.")] = DEFAULT_MODEL,
    yes: Annotated[bool, typer.Option("-y", "--yes", help="Accept all edits without asking.")] = False,
    write: Annotated[bool, typer.Option("-w", "--write", help="Write the result back to --file.")] = False,
) -> None:
    """Check grammar with a local Ollama model, show the diff, and accept edits."""
    if write and not file:
        raise typer.BadParameter("--write needs --file")
    if text is not None:
        original = text
    elif file:
        original = file.read_text()
    elif not sys.stdin.isatty():
        original = sys.stdin.read()
    else:
        raise typer.BadParameter("give TEXT, --file, or pipe text on stdin")

    try:
        with ui.status(f"Checking with {model}…") as status:
            corrected = correct_text(
                original, model,
                on_paragraph=lambda i, n: status.update(f"Checking with {model}… paragraph {i}/{n}"),
            )
    except LLMError as e:
        ui.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    edits = extract_edits(original, corrected)
    if not edits:
        ui.print("[green]No issues found.[/green]")
        if not write:
            sys.stdout.write(original)
        return

    diff = render_diff(original, edits)
    diff.rstrip()
    ui.print(diff)
    ui.print(f"\n[cyan]{len(edits)} edit(s) suggested.[/cyan]")

    if yes:
        accepted = edits
    else:
        stream = _tty_input()
        if stream is None:
            ui.print("[red]No terminal to ask on; re-run with --yes to accept all.[/red]")
            raise typer.Exit(1)
        accepted = choose_edits(original, edits, stream)

    result = apply_edits(original, accepted)
    if write:
        if accepted:
            file.write_text(result)
        ui.print(f"[green]Applied {len(accepted)}/{len(edits)} edit(s) to {file}.[/green]")
    else:
        ui.print(f"[green]Applied {len(accepted)}/{len(edits)} edit(s).[/green]\n")
        sys.stdout.write(result if result.endswith("\n") else result + "\n")
