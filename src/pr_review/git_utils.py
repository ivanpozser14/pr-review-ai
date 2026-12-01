"""Git utilities for extracting diffs and repository metadata."""

import subprocess
from dataclasses import dataclass
from pathlib import Path

_TRUNCATION_NOTICE = "\n\n... [diff truncated to stay within the character limit] ..."


class GitError(Exception):
    """Base error for Git operations."""


class NotAGitRepositoryError(GitError):
    """Raised when the current directory is not inside a Git repository."""


class EmptyDiffError(GitError):
    """Raised when there are no changes to review."""


@dataclass(frozen=True, slots=True)
class DiffResult:
    """Extracted git diff along with truncation metadata."""

    diff: str
    truncated: bool
    original_chars: int
    returned_chars: int
    source: str


def _run_git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Execute a git command safely with UTF-8 decoding."""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("Git executable not found. Please install Git and try again.") from exc


def ensure_git_repo(cwd: Path | None = None) -> Path:
    """Verify that cwd is inside a Git repository and return its root path."""
    result = _run_git(["rev-parse", "--show-toplevel"], cwd=cwd)
    if result.returncode != 0:
        raise NotAGitRepositoryError(
            "Current directory is not a Git repository. Run this command inside a Git repo."
        )
    return Path(result.stdout.strip())


def _truncate_diff(diff: str, max_chars: int) -> str:
    """Truncate a diff at a clean line boundary while keeping a truncation notice."""
    if len(diff) <= max_chars:
        return diff

    budget = max_chars - len(_TRUNCATION_NOTICE)
    if budget <= 0:
        return diff[:max_chars]

    sliced = diff[:budget]
    last_newline = sliced.rfind("\n")
    if last_newline > 0:
        sliced = sliced[:last_newline]

    return f"{sliced}{_TRUNCATION_NOTICE}"


def _build_diff_args(
    staged: bool,
    base_ref: str | None,
    target_ref: str | None,
) -> tuple[list[str], str]:
    """Build git diff arguments and a human-readable source label."""
    if base_ref:
        if target_ref:
            ref_range = f"{base_ref}...{target_ref}"
            return ["diff", ref_range], ref_range
        return ["diff", base_ref], base_ref

    if staged:
        return ["diff", "--cached"], "staged"

    return ["diff"], "working-tree"


def get_git_diff(
    staged: bool = True,
    base_ref: str | None = None,
    target_ref: str | None = None,
    max_chars: int = 12000,
    cwd: Path | None = None,
) -> DiffResult:
    """Extract the git diff for staged changes, working tree, or branch comparison."""
    if max_chars <= 0:
        raise ValueError("max_chars must be a positive integer.")

    ensure_git_repo(cwd=cwd)

    args, source = _build_diff_args(staged=staged, base_ref=base_ref, target_ref=target_ref)
    result = _run_git(args, cwd=cwd)
    if result.returncode != 0:
        stderr = result.stderr.strip() or "Unknown git diff error."
        raise GitError(f"Failed to extract git diff ({source}): {stderr}")

    raw_diff = result.stdout
    if not raw_diff.strip():
        if source == "staged":
            raise EmptyDiffError(
                "No staged changes found. Stage changes with 'git add' or use --unstaged."
            )
        raise EmptyDiffError(f"No changes found for '{source}'.")

    original_chars = len(raw_diff)
    truncated = original_chars > max_chars
    final_diff = _truncate_diff(raw_diff, max_chars) if truncated else raw_diff

    return DiffResult(
        diff=final_diff,
        truncated=truncated,
        original_chars=original_chars,
        returned_chars=len(final_diff),
        source=source,
    )
