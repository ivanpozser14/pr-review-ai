"""LLM client wrapper for structured PR review generation."""

import json
from collections.abc import Callable
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request

from pydantic import ValidationError

from pr_review.schemas import ReviewResult, Settings

_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})

SYSTEM_PROMPT = """You are a senior software engineer performing a focused, objective code review.

Rules:
- Report only real, actionable issues: bugs, security vulnerabilities, performance bottlenecks,
  or significant maintainability problems.
- Avoid nitpicks, style preferences, or speculative comments without evidence in the diff.
- Return ONLY a valid JSON object matching this exact schema:
{
  "risk_level": "low" | "medium" | "high",
  "summary": "Brief, accurate summary of the changes and main takeaways.",
  "findings": [
    {
      "file": "path/to/file.py",
      "severity": "low" | "medium" | "high",
      "category": "bug" | "security" | "maintainability" | "performance",
      "description": "Clear explanation of the issue.",
      "suggestion": "Concrete, actionable fix or improvement."
    }
  ]
}
- If there are no significant issues, return an empty "findings" list and "risk_level": "low".
"""


class LLMError(Exception):
    """Base error for LLM client operations."""


class LLMNetworkError(LLMError):
    """Raised on network failures or request timeouts."""


class LLMAPIError(LLMError):
    """Raised when the LLM provider returns an HTTP error response."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(message)


class LLMResponseFormatError(LLMError):
    """Raised when the LLM output is malformed or fails schema validation."""


HttpPostFn = Callable[[str, dict[str, str], dict[str, Any], float], str]


def _default_http_post(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_seconds: float,
) -> str:
    """Send a JSON POST request using the standard library HTTP client."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib_request.Request(url=url, data=body, headers=headers, method="POST")

    try:
        with urllib_request.urlopen(req, timeout=timeout_seconds) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib_error.HTTPError as exc:
        detail = _safe_read_http_error(exc)
        if exc.code in (401, 403):
            raise LLMAPIError(
                exc.code,
                "Authentication failed with the LLM provider. Verify LLM_API_KEY.",
            ) from exc
        if exc.code == 429:
            raise LLMAPIError(
                exc.code,
                f"LLM provider rate limit or quota exceeded (HTTP 429). {detail}".strip(),
            ) from exc
        raise LLMAPIError(
            exc.code,
            f"LLM provider returned HTTP {exc.code}. {detail}".strip(),
        ) from exc
    except (urllib_error.URLError, TimeoutError) as exc:
        raise LLMNetworkError(f"Network or timeout error calling LLM provider: {exc}") from exc


def _safe_read_http_error(exc: urllib_error.HTTPError) -> str:
    """Extract a short error message from an HTTP error body without leaking secrets."""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        message = parsed.get("error", {}).get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    except Exception:
        pass
    return exc.reason if isinstance(exc.reason, str) else ""


def _strip_json_fences(text: str) -> str:
    """Remove optional markdown code fences around JSON output."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _extract_candidate_text(raw_response: str) -> str:
    """Extract the generated text from a Gemini generateContent JSON response."""
    try:
        data = json.loads(raw_response)
    except json.JSONDecodeError as exc:
        raise LLMResponseFormatError("LLM provider returned invalid JSON envelope.") from exc

    try:
        candidates = data["candidates"]
        parts = candidates[0]["content"]["parts"]
        text = parts[0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMResponseFormatError(
            "LLM provider response did not contain expected candidate text."
        ) from exc

    if not isinstance(text, str) or not text.strip():
        raise LLMResponseFormatError("LLM provider returned an empty review response.")

    return _strip_json_fences(text)


class LLMClient:
    """Client for requesting structured code reviews from an LLM."""

    def __init__(
        self,
        settings: Settings,
        http_post: HttpPostFn | None = None,
    ) -> None:
        self.settings = settings
        self._http_post = http_post or _default_http_post

    def _build_url(self) -> str:
        return f"{_GEMINI_API_BASE}/{self.settings.llm_model}:generateContent"

    def _build_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self.settings.llm_api_key.get_secret_value(),
        }

    def _build_payload(self, diff: str) -> dict[str, Any]:
        return {
            "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": (
                                "Review the following git diff and respond with JSON only:\n\n"
                                f"{diff}"
                            )
                        }
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }

    def review_diff(self, diff: str) -> ReviewResult:
        """Send a git diff to the LLM and return a validated ReviewResult."""
        if not diff.strip():
            raise ValueError("Cannot review an empty diff.")

        url = self._build_url()
        headers = self._build_headers()
        payload = self._build_payload(diff)
        max_attempts = self.settings.llm_max_retries + 1

        last_error: LLMError | None = None

        for attempt in range(max_attempts):
            try:
                raw_response = self._http_post(
                    url,
                    headers,
                    payload,
                    self.settings.llm_timeout_seconds,
                )
                candidate_text = _extract_candidate_text(raw_response)
                return ReviewResult.model_validate_json(candidate_text)
            except ValidationError as exc:
                last_error = LLMResponseFormatError(
                    f"LLM output did not match ReviewResult schema: {exc}"
                )
            except LLMResponseFormatError as exc:
                last_error = exc
            except LLMNetworkError as exc:
                last_error = exc
            except LLMAPIError as exc:
                if exc.status_code not in _TRANSIENT_HTTP_CODES or attempt == max_attempts - 1:
                    raise
                last_error = exc

        assert last_error is not None
        raise last_error
