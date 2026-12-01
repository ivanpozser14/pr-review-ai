"""Console and JSON output formatting for pr-review-ai."""

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from pr_review.git_utils import DiffResult
from pr_review.schemas import ReviewResult, RiskLevel, Severity

_RISK_STYLES: dict[RiskLevel, str] = {
    "low": "bold green",
    "medium": "bold yellow",
    "high": "bold red",
}

_SEVERITY_STYLES: dict[Severity, str] = {
    "low": "cyan",
    "medium": "yellow",
    "high": "bold red",
}


def format_review_json(result: ReviewResult) -> str:
    """Serialize a ReviewResult into formatted JSON."""
    return result.model_dump_json(indent=2)


def render_review_console(
    result: ReviewResult,
    console: Console,
    diff_info: DiffResult | None = None,
) -> None:
    """Render a structured code review report to the terminal using Rich."""
    if diff_info is not None and diff_info.truncated:
        console.print(
            f"[yellow]Warning:[/yellow] Diff from [bold]{diff_info.source}[/bold] "
            f"was truncated from {diff_info.original_chars} to "
            f"{diff_info.returned_chars} characters to fit the context limit."
        )

    risk_style = _RISK_STYLES[result.risk_level]
    header = Text()
    header.append("Risk Level: ", style="bold")
    header.append(result.risk_level.upper(), style=risk_style)
    header.append(f"\n\n{result.summary}")

    console.print(Panel(header, title="PR Review Summary", border_style="blue"))

    if not result.findings:
        console.print("[green]No significant issues found in the reviewed diff.[/green]")
        return

    table = Table(
        title=f"Findings ({len(result.findings)})",
        show_lines=True,
        expand=True,
    )
    table.add_column("File", style="bold white", ratio=2)
    table.add_column("Severity", justify="center", width=10)
    table.add_column("Category", style="magenta", width=16)
    table.add_column("Description", ratio=4)
    table.add_column("Suggestion", ratio=4)

    for finding in result.findings:
        sev_style = _SEVERITY_STYLES[finding.severity]
        table.add_row(
            finding.file,
            Text(finding.severity.upper(), style=sev_style),
            finding.category,
            finding.description,
            finding.suggestion,
        )

    console.print(table)
