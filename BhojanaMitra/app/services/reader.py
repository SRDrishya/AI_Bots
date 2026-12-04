"""Reads a file from the recipes folder into something the AI can take.

Text files are passed as text; PDFs and images are passed as-is (both Gemini and Claude read
them directly, including scanned PDFs and photos of handwritten recipes).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

TEXT_TYPES = {".txt": "text/plain", ".md": "text/markdown"}
BINARY_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
SUPPORTED = {**TEXT_TYPES, **BINARY_TYPES}
MAX_IMAGE_BYTES = 5 * 1024 * 1024     # Claude's per-image limit
MAX_PDF_BYTES = 30 * 1024 * 1024


class UnsupportedFile(ValueError):
    """The file can't be sent to the AI. `reason` is a code the UI turns into a message:
    unsupported_type | empty | too_big (then `limit_mb` is set)."""

    def __init__(self, reason: str, limit_mb: int | None = None):
        super().__init__(reason if limit_mb is None else f"{reason} (limit {limit_mb} MB)")
        self.reason = reason
        self.limit_mb = limit_mb


@dataclass
class SourceContent:
    file_name: str
    mime_type: str
    text: str | None = None      # set for text files
    data: bytes | None = None    # set for PDFs and images

    @property
    def is_text(self) -> bool:
        return self.text is not None


MAX_TEXT_BYTES = 1024 * 1024

# Largest allowed file per type, in MB. The upload API returns this table so the UI can check
# files before sending them; the backend still enforces it.
SIZE_LIMITS_MB = {
    suffix: (MAX_TEXT_BYTES if suffix in TEXT_TYPES
             else MAX_PDF_BYTES if mime == "application/pdf" else MAX_IMAGE_BYTES) // (1024 * 1024)
    for suffix, mime in SUPPORTED.items()
}
MAX_UPLOAD_BYTES = max(SIZE_LIMITS_MB.values()) * 1024 * 1024


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED


def check_upload(suffix: str, size: int) -> None:
    """Raise UnsupportedFile if a file of this type and size can't be read."""
    if suffix not in SUPPORTED:
        raise UnsupportedFile("unsupported_type")
    if size == 0:
        raise UnsupportedFile("empty")
    if size > SIZE_LIMITS_MB[suffix] * 1024 * 1024:
        raise UnsupportedFile("too_big", SIZE_LIMITS_MB[suffix])


def read_source(path: Path) -> SourceContent:
    suffix = path.suffix.lower()
    check_upload(suffix, path.stat().st_size)
    if suffix in TEXT_TYPES:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            raise UnsupportedFile("empty")
        return SourceContent(path.name, TEXT_TYPES[suffix], text=text)
    return SourceContent(path.name, BINARY_TYPES[suffix], data=path.read_bytes())
