"""CLI and formatter tests for pr-review-ai."""

from io import StringIO

import pytest
from pydantic import SecretStr
from rich.console import Console
from typer.testing import CliRunner

from pr_review.cli import app
from pr_review.formatter import format_review_json, render_review_console
from pr_review.git_utils import DiffResult, EmptyDiffError, NotAGitRepositoryError
from pr_review.llm_client import LLMNetworkError
from pr_review.schemas import ConfigurationError, ReviewFinding, ReviewResult, Settings

runner = CliRunner()


def _sample_settings() -> Settings:
    return Settings(
        LLM_API_KEY=SecretStr("test-key-12345"),
        LLM_MODEL="gemini-2.5-flash",
        LLM_TIMEOUT_SECONDS=5.0,
        LLM_MAX_RETRIES=0,
        MAX_DIFF_CHARS=5000,
    )


def _sample_review(risk_level: str = "medium", with_findings: bool = True) -> ReviewResult:
    findings = (
        [
            ReviewFinding(
                file="src/app.py",
                severity="high",
                category="bug",
                description="Potential division by zero.",
                suggestion="Guard against zero before dividing.",
            )
        ]
        if with_findings
        else []
    )
    return ReviewResult(
        risk_level=risk_level,  # type: ignore[arg-type]
        summary="Updated calculation logic.",
        findings=findings,
    )


def test_cli_check() -> None:
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 0
    assert "pr-review-ai CLI is ready." in result.stdout


def test_cli_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "pr-review-ai" in result.stdout


def test_formatter_console_with_findings_and_truncation() -> None:
    buf = StringIO()
    test_console = Console(file=buf, force_terminal=False, width=120)
    review = _sample_review()
    diff_info = DiffResult(
        diff="diff --git ...",
        truncated=True,
        original_chars=20000,
        returned_chars=12000,
        source="staged",
    )

    render_review_console(review, console=test_console, diff_info=diff_info)
    output = buf.getvalue()

    assert "Warning:" in output
    assert "20000" in output
    assert "MEDIUM" in output
    assert "src/app.py" in output
    assert "Potential division by zero." in output


def test_formatter_console_no_findings() -> None:
    buf = StringIO()
    test_console = Console(file=buf, force_terminal=False, width=120)
    render_review_console(
        _sample_review(risk_level="low", with_findings=False),
        console=test_console,
    )
    output = buf.getvalue()

    assert "LOW" in output
    assert "No significant issues found" in output


def test_formatter_json_roundtrip() -> None:
    review = _sample_review()
    raw_json = format_review_json(review)
    parsed = ReviewResult.model_validate_json(raw_json)
    assert parsed == review


def test_cli_review_json_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pr_review.cli.load_settings", _sample_settings)
    monkeypatch.setattr(
        "pr_review.cli.get_git_diff",
        lambda **kwargs: DiffResult(
            diff="diff --git a/x.py b/x.py\n+x = 1",
            truncated=False,
            original_chars=30,
            returned_chars=30,
            source="staged",
        ),
    )
    monkeypatch.setattr(
        "pr_review.cli.LLMClient.review_diff",
        lambda self, diff: _sample_review(risk_level="low", with_findings=False),
    )

    result = runner.invoke(app, ["review", "--json"])
    assert result.exit_code == 0
    parsed = ReviewResult.model_validate_json(result.stdout)
    assert parsed.risk_level == "low"


def test_cli_review_fail_on_high(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pr_review.cli.load_settings", _sample_settings)
    monkeypatch.setattr(
        "pr_review.cli.get_git_diff",
        lambda **kwargs: DiffResult(
            diff="diff --git a/x.py b/x.py\n+x = 1",
            truncated=False,
            original_chars=30,
            returned_chars=30,
            source="staged",
        ),
    )
    monkeypatch.setattr(
        "pr_review.cli.LLMClient.review_diff",
        lambda self, diff: _sample_review(risk_level="high"),
    )

    result = runner.invoke(app, ["review", "--fail-on-high"])
    assert result.exit_code == 2
    assert "HIGH" in result.stdout


def test_cli_review_handles_empty_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pr_review.cli.load_settings", _sample_settings)

    def raise_empty(**kwargs: object) -> DiffResult:
        raise EmptyDiffError("No staged changes found.")

    monkeypatch.setattr("pr_review.cli.get_git_diff", raise_empty)

    result = runner.invoke(app, ["review"])
    assert result.exit_code == 1


def test_cli_review_handles_not_git_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pr_review.cli.load_settings", _sample_settings)

    def raise_not_repo(**kwargs: object) -> DiffResult:
        raise NotAGitRepositoryError("Not a git repository.")

    monkeypatch.setattr("pr_review.cli.get_git_diff", raise_not_repo)

    result = runner.invoke(app, ["review"])
    assert result.exit_code == 1


def test_cli_review_handles_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_config() -> Settings:
        raise ConfigurationError("LLM_API_KEY is missing.")

    monkeypatch.setattr("pr_review.cli.load_settings", raise_config)

    result = runner.invoke(app, ["review"])
    assert result.exit_code == 1


def test_cli_review_handles_llm_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pr_review.cli.load_settings", _sample_settings)
    monkeypatch.setattr(
        "pr_review.cli.get_git_diff",
        lambda **kwargs: DiffResult(
            diff="diff --git a/x.py b/x.py\n+x = 1",
            truncated=False,
            original_chars=30,
            returned_chars=30,
            source="staged",
        ),
    )

    def raise_llm(self: object, diff: str) -> ReviewResult:
        raise LLMNetworkError("Timeout")

    monkeypatch.setattr("pr_review.cli.LLMClient.review_diff", raise_llm)

    result = runner.invoke(app, ["review"])
    assert result.exit_code == 1


def test_cli_review_rejects_target_without_base() -> None:
    result = runner.invoke(app, ["review", "--target", "HEAD"])
    assert result.exit_code == 2
