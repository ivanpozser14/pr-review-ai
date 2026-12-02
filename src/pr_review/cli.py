"""CLI entrypoint for pr-review-ai."""

import typer
from rich.console import Console

from pr_review.formatter import format_review_json, render_review_console
from pr_review.git_utils import EmptyDiffError, GitError, get_git_diff
from pr_review.llm_client import LLMClient, LLMError
from pr_review.schemas import ConfigurationError, load_settings

app = typer.Typer(
    name="pr-review",
    help="CLI and CI/CD tool for analyzing git diffs with LLMs.",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


@app.command()
def version() -> None:
    """Show the current pr-review-ai version."""
    from pr_review import __version__
    
    console.print(f"[bold green]pr-review-ai[/bold green] v{__version__}")


@app.command()
def check() -> None:
    """Run a quick sanity check on the CLI."""
    console.print("[bold cyan]pr-review-ai CLI is ready.[/bold cyan]")


@app.command()
def review(
    staged: bool = typer.Option(
        True,
        "--staged/--unstaged",
        help="Review staged changes (--staged) or working tree changes (--unstaged).",
    ),
    base: str | None = typer.Option(
        None,
        "--base",
        help="Base git ref (branch or commit) to compare against.",
    ),
    target: str | None = typer.Option(
        None,
        "--target",
        help="Optional target git ref (used together with --base).",
    ),
    max_chars: int | None = typer.Option(
        None,
        "--max-chars",
        min=1,
        help="Override maximum diff characters sent to the LLM.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Output the structured review result as JSON.",
    ),
    fail_on_high: bool = typer.Option(
        False,
        "--fail-on-high",
        help="Exit with code 2 when the overall risk level is high.",
    ),
) -> None:
    """Analyze a git diff with an LLM and print a structured code review."""
    if target is not None and base is None:
        raise typer.BadParameter("--target requires --base.")

    try:
        settings = load_settings()
    except ConfigurationError as exc:
        err_console.print(f"[bold red]Configuration error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    char_limit = max_chars if max_chars is not None else settings.max_diff_chars

    try:
        diff_result = get_git_diff(
            staged=staged,
            base_ref=base,
            target_ref=target,
            max_chars=char_limit,
        )
    except EmptyDiffError as exc:
        err_console.print(f"[yellow]Nothing to review:[/yellow] {exc}")
        raise typer.Exit(code=1) from exc
    except GitError as exc:
        err_console.print(f"[bold red]Git error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    client = LLMClient(settings=settings)
    try:
        review_result = client.review_diff(diff_result.diff)
    except LLMError as exc:
        err_console.print(f"[bold red]LLM error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(format_review_json(review_result))
    else:
        render_review_console(review_result, console=console, diff_info=diff_result)

    if fail_on_high and review_result.risk_level == "high":
        raise typer.Exit(code=2)


if __name__ == "__main__":
    app()
