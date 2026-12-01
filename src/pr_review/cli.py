"""CLI entrypoint for pr-review-ai."""

import typer
from rich.console import Console

app = typer.Typer(
    name="pr-review",
    help="CLI and CI/CD tool for analyzing git diffs with LLMs.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def version() -> None:
    """Show the current pr-review-ai version."""
    from pr_review import __version__

    console.print(f"[bold green]pr-review-ai[/bold green] v{__version__}")


@app.command()
def check() -> None:
    """Run a quick sanity check on the CLI."""
    console.print("[bold cyan]pr-review-ai CLI is ready.[/bold cyan]")


if __name__ == "__main__":
    app()
