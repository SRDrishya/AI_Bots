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
    """The file can't be sent to the AI (unknown type, empty, or too big)."""


@dataclass
class SourceContent:
    file_name: str
    mime_type: str
    text: str | None = None      # set for text files
    data: bytes | None = None    # set for PDFs and images

    @property
    def is_text(self) -> bool:
        return self.text is not None


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED


def read_source(path: Path) -> SourceContent:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise UnsupportedFile(f"{suffix or 'Files without an extension'} isn't supported "
                              f"(use {', '.join(sorted(SUPPORTED))})")
    if suffix in TEXT_TYPES:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            raise UnsupportedFile("The file is empty")
        return SourceContent(path.name, TEXT_TYPES[suffix], text=text)

    data = path.read_bytes()
    if not data:
        raise UnsupportedFile("The file is empty")
    mime_type = BINARY_TYPES[suffix]
    limit = MAX_PDF_BYTES if mime_type == "application/pdf" else MAX_IMAGE_BYTES
    if len(data) > limit:
        raise UnsupportedFile(f"The file is too big ({len(data) / (1024 * 1024):.1f} MB, "
                              f"limit {limit // (1024 * 1024)} MB)")
    return SourceContent(path.name, mime_type, data=data)
