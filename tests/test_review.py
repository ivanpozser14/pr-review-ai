"""Initial smoke tests for pr-review-ai."""

from typer.testing import CliRunner

from pr_review.cli import app

runner = CliRunner()


def test_cli_check() -> None:
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 0
    assert "pr-review-ai CLI is ready." in result.stdout
