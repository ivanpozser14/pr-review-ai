"""Unit tests for Phase 1 modules: schemas, git_utils, and llm_client."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from pr_review.git_utils import (
    EmptyDiffError,
    NotAGitRepositoryError,
    get_git_diff,
)
from pr_review.llm_client import (
    LLMAPIError,
    LLMClient,
    LLMNetworkError,
    LLMResponseFormatError,
)
from pr_review.schemas import (
    ConfigurationError,
    ReviewResult,
    Settings,
    load_settings,
)


def _make_settings(max_retries: int = 1) -> Settings:
    return Settings(
        LLM_API_KEY=SecretStr("test-key-12345"),
        LLM_MODEL="gemini-2.5-flash",
        LLM_TIMEOUT_SECONDS=5.0,
        LLM_MAX_RETRIES=max_retries,
        MAX_DIFF_CHARS=12000,
    )


def _gemini_envelope(text: str) -> str:
    return json.dumps(
        {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": text}],
                    }
                }
            ]
        }
    )


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )


# --- Schema & Settings tests ---


def test_review_result_valid() -> None:
    payload = {
        "risk_level": "medium",
        "summary": "Added input validation to user login.",
        "findings": [
            {
                "file": "src/auth.py",
                "severity": "high",
                "category": "security",
                "description": "Password comparison is not constant-time.",
                "suggestion": "Use hmac.compare_digest for token/password checks.",
            }
        ],
    }
    result = ReviewResult.model_validate(payload)
    assert result.risk_level == "medium"
    assert len(result.findings) == 1
    assert result.findings[0].category == "security"


def test_review_result_rejects_invalid_fields() -> None:
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(
            {
                "risk_level": "critical",  # invalid literal
                "summary": "Summary",
                "findings": [],
            }
        )

    with pytest.raises(ValidationError):
        ReviewResult.model_validate(
            {
                "risk_level": "low",
                "summary": "Summary",
                "findings": [],
                "extra_field": "not allowed",
            }
        )


def test_load_settings_missing_or_placeholder_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")

    with pytest.raises(ConfigurationError):
        load_settings()

    monkeypatch.setenv("LLM_API_KEY", "your_api_key_here")
    with pytest.raises(ConfigurationError):
        load_settings()


def test_load_settings_valid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_API_KEY", "real-looking-test-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")

    settings = load_settings()
    assert settings.llm_model == "gemini-2.5-flash"
    assert settings.llm_api_key.get_secret_value() == "real-looking-test-key"


# --- Git utils tests ---


def test_get_git_diff_outside_repo(tmp_path: Path) -> None:
    with pytest.raises(NotAGitRepositoryError):
        get_git_diff(cwd=tmp_path)


def test_get_git_diff_empty_staged(tmp_path: Path) -> None:
    _init_git_repo(tmp_path)
    with pytest.raises(EmptyDiffError):
        get_git_diff(staged=True, cwd=tmp_path)


def test_get_git_diff_staged_and_truncation(tmp_path: Path) -> None:
    _init_git_repo(tmp_path)
    sample_file = tmp_path / "app.py"
    sample_file.write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True, capture_output=True)

    result = get_git_diff(staged=True, max_chars=5000, cwd=tmp_path)
    assert result.source == "staged"
    assert result.truncated is False
    assert "def hello():" in result.diff

    # Now test truncation with a small max_chars limit
    truncated_result = get_git_diff(staged=True, max_chars=80, cwd=tmp_path)
    assert truncated_result.truncated is True
    assert truncated_result.returned_chars <= 80
    assert truncated_result.original_chars > truncated_result.returned_chars


def test_get_git_diff_unstaged(tmp_path: Path) -> None:
    _init_git_repo(tmp_path)
    sample_file = tmp_path / "app.py"
    sample_file.write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    sample_file.write_text("x = 2\n", encoding="utf-8")
    result = get_git_diff(staged=False, cwd=tmp_path)
    assert result.source == "working-tree"
    assert "-x = 1" in result.diff
    assert "+x = 2" in result.diff


# --- LLM client tests ---


def test_llm_client_success_with_fenced_json() -> None:
    valid_json = json.dumps(
        {
            "risk_level": "low",
            "summary": "Renamed variable for clarity.",
            "findings": [],
        }
    )

    def fake_post(
        url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
    ) -> str:
        assert "x-goog-api-key" in headers
        assert "gemini-2.5-flash:generateContent" in url
        return _gemini_envelope(f"```json\n{valid_json}\n```")

    client = LLMClient(settings=_make_settings(), http_post=fake_post)
    result = client.review_diff("diff --git a/a.py b/a.py\n+x = 1")
    assert result.risk_level == "low"
    assert result.findings == []


def test_llm_client_retries_on_bad_json_then_succeeds() -> None:
    valid_json = json.dumps(
        {
            "risk_level": "low",
            "summary": "Clean change.",
            "findings": [],
        }
    )
    responses = iter(
        [
            _gemini_envelope("not valid json"),
            _gemini_envelope(valid_json),
        ]
    )

    def fake_post(
        url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
    ) -> str:
        return next(responses)

    client = LLMClient(settings=_make_settings(max_retries=1), http_post=fake_post)
    result = client.review_diff("diff --git a/a.py b/a.py\n+x = 1")
    assert result.summary == "Clean change."


def test_llm_client_raises_on_persistent_invalid_schema() -> None:
    bad_schema_json = json.dumps({"risk_level": "unknown", "summary": "Oops", "findings": []})

    def fake_post(
        url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
    ) -> str:
        return _gemini_envelope(bad_schema_json)

    client = LLMClient(settings=_make_settings(max_retries=1), http_post=fake_post)
    with pytest.raises(LLMResponseFormatError):
        client.review_diff("diff --git a/a.py b/a.py\n+x = 1")


def test_llm_client_does_not_retry_auth_error() -> None:
    calls = 0

    def fake_post(
        url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
    ) -> str:
        nonlocal calls
        calls += 1
        raise LLMAPIError(401, "Authentication failed")

    client = LLMClient(settings=_make_settings(max_retries=2), http_post=fake_post)
    with pytest.raises(LLMAPIError) as exc_info:
        client.review_diff("diff --git a/a.py b/a.py\n+x = 1")

    assert exc_info.value.status_code == 401
    assert calls == 1


def test_llm_client_retries_network_error_and_fails() -> None:
    calls = 0

    def fake_post(
        url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
    ) -> str:
        nonlocal calls
        calls += 1
        raise LLMNetworkError("Request timed out")

    client = LLMClient(settings=_make_settings(max_retries=2), http_post=fake_post)
    with pytest.raises(LLMNetworkError):
        client.review_diff("diff --git a/a.py b/a.py\n+x = 1")

    assert calls == 3


def test_llm_client_rejects_empty_diff() -> None:
    client = LLMClient(settings=_make_settings())
    with pytest.raises(ValueError):
        client.review_diff("   \n  ")
