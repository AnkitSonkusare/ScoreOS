from __future__ import annotations

import hashlib
import mimetypes
import re
from pathlib import Path

from app.core.exceptions import ScoreOSError


ALLOWED_EXTENSIONS: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain",
    "md": "text/markdown",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

# Lightweight magic-byte checks to guard against spoofed extensions
_MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "webp": (b"RIFF",),
    "docx": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
    "pptx": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
    "xlsx": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
}


def sanitize_filename(filename: str) -> str:
    """Strips directory components and unsafe characters while keeping readable names."""
    base = Path(filename.replace("\\", "/")).name
    base = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", "_", base).strip(" .")
    if not base:
        return "document"
    if len(base) > 220:
        stem = Path(base).stem[:190]
        suffix = Path(base).suffix[:20]
        base = f"{stem}{suffix}"
    return base


def extract_extension(filename: str) -> str:
    return Path(filename).suffix.lower().lstrip(".")


def validate_upload(
    filename: str,
    content: bytes,
    max_bytes: int,
    declared_mime: str | None = None,
) -> tuple[str, str, str, str]:
    """Validates an uploaded file and returns (safe_name, ext, mime_type, sha256)."""
    safe_name = sanitize_filename(filename)
    ext = extract_extension(safe_name)
    if ext not in ALLOWED_EXTENSIONS:
        supported = ", ".join(sorted(ALLOWED_EXTENSIONS.keys()))
        raise ScoreOSError(
            f"Unsupported file type '.{ext or 'unknown'}'. Supported types: {supported}.",
            code="unsupported_file_type",
            status_code=400,
        )
    if len(content) == 0:
        raise ScoreOSError("File is empty.", code="empty_file", status_code=400)
    if len(content) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ScoreOSError(
            f"File exceeds the {max_mb} MB upload limit.",
            code="file_too_large",
            status_code=413,
        )

    signatures = _MAGIC_SIGNATURES.get(ext)
    if signatures and not any(content.startswith(sig) for sig in signatures):
        raise ScoreOSError(
            f"File contents do not match the '.{ext}' format.",
            code="invalid_file_signature",
            status_code=400,
        )

    mime_type = (
        declared_mime
        if declared_mime and declared_mime != "application/octet-stream"
        else mimetypes.guess_type(safe_name)[0] or ALLOWED_EXTENSIONS[ext]
    )
    digest = hashlib.sha256(content).hexdigest()
    return safe_name, ext, mime_type, digest


def resolve_safe_child(base_dir: Path, relative_path: str) -> Path:
    """Prevents path traversal outside ``base_dir``."""
    resolved_base = base_dir.resolve()
    candidate = (resolved_base / relative_path).resolve()
    if resolved_base != candidate and resolved_base not in candidate.parents:
        raise ScoreOSError("Invalid file path.", code="path_traversal_blocked", status_code=400)
    return candidate
