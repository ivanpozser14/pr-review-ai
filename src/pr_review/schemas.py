"""Pydantic schemas and centralized settings for pr-review-ai."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RiskLevel = Literal["low", "medium", "high"]
Severity = Literal["low", "medium", "high"]
Category = Literal["bug", "security", "maintainability", "performance"]

_PLACEHOLDER_API_KEYS = frozenset({"your_api_key_here", "changeme", "replace_me"})


class ConfigurationError(Exception):
    """Raised when required application configuration is missing or invalid."""


class ReviewFinding(BaseModel):
    """A single actionable code review finding."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file: str = Field(
        min_length=1,
        description="Relative path of the file where the issue was found.",
    )
    severity: Severity = Field(
        description="Impact severity of the finding: low, medium, or high.",
    )
    category: Category = Field(
        description="Finding category: bug, security, maintainability, or performance.",
    )
    description: str = Field(
        min_length=1,
        description="Clear, objective explanation of the problem.",
    )
    suggestion: str = Field(
        min_length=1,
        description="Concrete, actionable recommendation to fix or improve the code.",
    )


class ReviewResult(BaseModel):
    """Structured output returned by the LLM code review."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    risk_level: RiskLevel = Field(
        description="Overall risk assessment of the reviewed changes.",
    )
    summary: str = Field(
        min_length=1,
        description="Concise summary of the changes and main takeaways.",
    )
    findings: list[ReviewFinding] = Field(
        default_factory=list,
        description="List of specific findings detected in the diff.",
    )


class Settings(BaseSettings):
    """Centralized configuration loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        str_strip_whitespace=True,
    )

    llm_api_key: SecretStr = Field(alias="LLM_API_KEY")
    llm_model: str = Field(alias="LLM_MODEL", min_length=1)
    llm_timeout_seconds: float = Field(default=30.0, alias="LLM_TIMEOUT_SECONDS", gt=0)
    llm_max_retries: int = Field(default=2, alias="LLM_MAX_RETRIES", ge=0, le=5)
    max_diff_chars: int = Field(default=12000, alias="MAX_DIFF_CHARS", gt=0)

    @field_validator("llm_api_key")
    @classmethod
    def validate_api_key(cls, value: SecretStr) -> SecretStr:
        """Ensure the API key is present and not an unedited placeholder."""
        raw = value.get_secret_value().strip()
        if not raw or raw.lower() in _PLACEHOLDER_API_KEYS:
            raise ValueError(
                "LLM_API_KEY is missing or still set to a placeholder value. "
                "Set a valid key in your environment or .env file."
            )
        return SecretStr(raw)


def load_settings() -> Settings:
    """Load and validate application settings with user-friendly error messages."""
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        missing_or_invalid = [
            ".".join(str(part) for part in err["loc"]) or "settings"
            for err in exc.errors()
        ]
        fields = ", ".join(missing_or_invalid)
        raise ConfigurationError(
            f"Invalid or missing configuration ({fields}). "
            "Check your environment variables or .env file."
        ) from exc
