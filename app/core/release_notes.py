"""Centralized release-notes loader parsed from CHANGELOG.md for UI display."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DEFAULT_CHANGELOG_PATH = Path(__file__).resolve().parents[2] / "CHANGELOG.md"

_VERSION_HEADER_RE = re.compile(
    r"^##\s+\[(?P<version>[^\]]+)\](?:\s*-\s*(?P<date>\d{4}-\d{2}-\d{2}))?"
)
_BULLET_RE = re.compile(r"^(?P<indent>\s*)-\s+(?P<text>.+?)\s*$")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_MD_CODE_RE = re.compile(r"`([^`]+)`")


@dataclass(frozen=True, slots=True)
class ReleaseSummary:
    """Concise structured release highlights for one application version."""

    version: str
    release_date: str | None
    highlights: tuple[str, ...]
    extra_count: int = 0


def _clean_markdown_inline(text: str) -> str:
    """Strip inline markdown syntax cleanly into readable plain UI text."""
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = _MD_BOLD_RE.sub(r"\1", cleaned)
    cleaned = _MD_CODE_RE.sub(r"\1", cleaned)
    return " ".join(cleaned.split())


def _truncate_bullet(text: str, max_chars: int = 190) -> str:
    """Keep hover release bullets crisp and readable at a glance."""
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 3].rsplit(" ", 1)[0].rstrip(",;:-")
    return f"{cut}..."


def parse_changelog_entry(
    markdown_text: str,
    target_version: str,
    max_items: int = 8,
) -> ReleaseSummary:
    """Extract highlights for `target_version` (or the latest release section as fallback)."""
    lines = markdown_text.splitlines()
    sections: list[tuple[str, str | None, list[str]]] = []

    current_ver: str | None = None
    current_date: str | None = None
    current_lines: list[str] = []

    for line in lines:
        match = _VERSION_HEADER_RE.match(line.strip())
        if match:
            if current_ver is not None:
                sections.append((current_ver, current_date, current_lines))
            current_ver = match.group("version").strip()
            current_date = match.group("date")
            current_lines = []
        elif current_ver is not None:
            current_lines.append(line)

    if current_ver is not None:
        sections.append((current_ver, current_date, current_lines))

    if not sections:
        return ReleaseSummary(version=target_version, release_date=None, highlights=(), extra_count=0)

    selected = next(
        (sec for sec in sections if sec[0].lower() == target_version.strip().lower()),
        sections[0],
    )
    _, release_date, body_lines = selected

    raw_bullets: list[tuple[int, str]] = []
    for line in body_lines:
        bullet_match = _BULLET_RE.match(line)
        if bullet_match:
            indent_len = len(bullet_match.group("indent").replace("\t", "  "))
            raw_bullets.append((indent_len, bullet_match.group("text")))

    flattened: list[str] = []
    for idx, (indent_len, raw_text) in enumerate(raw_bullets):
        cleaned = _clean_markdown_inline(raw_text)
        next_is_child = idx + 1 < len(raw_bullets) and raw_bullets[idx + 1][0] > indent_len
        if next_is_child and cleaned.rstrip().endswith(":"):
            # Skip parent group headers (a line ending in ":") when detailed child bullets follow.
            continue
        if cleaned:
            flattened.append(_truncate_bullet(cleaned))

    visible = tuple(flattened[:max_items])
    extra_count = max(0, len(flattened) - len(visible))
    return ReleaseSummary(
        version=target_version,
        release_date=release_date,
        highlights=visible,
        extra_count=extra_count,
    )


@lru_cache(maxsize=8)
def _load_cached_release_notes(
    path_str: str,
    mtime_ns: int,
    size_bytes: int,
    target_version: str,
    max_items: int,
) -> ReleaseSummary:
    del mtime_ns, size_bytes  # Invalidate cache whenever CHANGELOG.md changes on disk.
    text = Path(path_str).read_text(encoding="utf-8")
    return parse_changelog_entry(text, target_version=target_version, max_items=max_items)


def _resolve_changelog_path(changelog_path: Path | None) -> Path:
    if changelog_path is not None:
        return changelog_path
    cwd_path = Path("CHANGELOG.md")
    if cwd_path.exists():
        return cwd_path
    return DEFAULT_CHANGELOG_PATH


def get_release_notes(
    app_version: str,
    changelog_path: Path | None = None,
    max_items: int = 8,
) -> ReleaseSummary:
    """Load cached release highlights from CHANGELOG.md, refreshing automatically on edits."""
    path = _resolve_changelog_path(changelog_path)
    try:
        stat = path.stat()
    except OSError:
        return ReleaseSummary(version=app_version, release_date=None, highlights=(), extra_count=0)
    return _load_cached_release_notes(
        str(path.resolve()),
        stat.st_mtime_ns,
        stat.st_size,
        app_version,
        max_items,
    )
