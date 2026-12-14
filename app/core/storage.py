"""File storage abstraction and crash-safe local implementation."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol


_SAFE_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class StoredFile:
    """Metadata returned after storing a file safely."""

    relative_path: str
    sha256: str
    size_bytes: int


class FileStorage(Protocol):
    """Swappable interface for storing original documents and derived previews."""

    def save_original(self, doc_id: str, original_filename: str, content: bytes) -> StoredFile:
        """Persist original file unchanged and return relative path + SHA-256."""
        ...

    def save_preview(self, doc_id: str, png_bytes: bytes, page_index: int = 1) -> str:
        """Persist derived preview PNG and return relative path."""
        ...

    def save_derived(self, doc_id: str, suffix: str, content: bytes) -> str:
        """Persist derived working/rotated image copy separately from original."""
        ...

    def exists(self, relative_path: str) -> bool:
        """Check whether relative_path exists inside storage root."""
        ...

    def resolve_path(self, relative_path: str) -> Path:
        """Resolve a relative storage path safely under storage root."""
        ...

    def read_bytes(self, relative_path: str) -> bytes:
        """Read file bytes safely from storage."""
        ...


def sanitize_filename(filename: str) -> str:
    """Strip paths and unsafe characters while keeping a safe extension."""
    base = Path(filename or "upload.bin").name
    cleaned = _SAFE_CHARS_RE.sub("_", base).strip("._")
    if not cleaned:
        return "upload.bin"
    if len(cleaned) > 80:
        stem = Path(cleaned).stem[:64]
        suffix = Path(cleaned).suffix[:12]
        cleaned = f"{stem}{suffix}"
    return cleaned


def _atomic_write(target: Path, content: bytes) -> None:
    """Write bytes atomically using temp file in target directory + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


class LocalFileStorage:
    """Local filesystem storage rooted at Settings.data_dir."""

    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def save_original(self, doc_id: str, original_filename: str, content: bytes) -> StoredFile:
        now = datetime.now(timezone.utc)
        safe_name = sanitize_filename(original_filename)
        rel = Path("bills") / f"{now.year:04d}" / f"{now.month:02d}" / f"{doc_id}_{safe_name}"
        target = self.resolve_path(rel.as_posix())
        _atomic_write(target, content)
        digest = hashlib.sha256(content).hexdigest()
        return StoredFile(
            relative_path=rel.as_posix(),
            sha256=digest,
            size_bytes=len(content),
        )

    def save_preview(self, doc_id: str, png_bytes: bytes, page_index: int = 1) -> str:
        name = f"{doc_id}.png" if page_index <= 1 else f"{doc_id}_p{page_index}.png"
        rel = Path("previews") / name
        target = self.resolve_path(rel.as_posix())
        _atomic_write(target, png_bytes)
        return rel.as_posix()

    def save_derived(self, doc_id: str, suffix: str, content: bytes) -> str:
        safe_suffix = sanitize_filename(suffix)
        rel = Path("derived") / f"{doc_id}_{safe_suffix}"
        target = self.resolve_path(rel.as_posix())
        _atomic_write(target, content)
        return rel.as_posix()

    def exists(self, relative_path: str) -> bool:
        try:
            return self.resolve_path(relative_path).is_file()
        except ValueError:
            return False

    def resolve_path(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError(f"Path traversal rejected: {relative_path}")
        return candidate

    def read_bytes(self, relative_path: str) -> bytes:
        return self.resolve_path(relative_path).read_bytes()
