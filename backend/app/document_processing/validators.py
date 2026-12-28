from __future__ import annotations

import hashlib
import re
import zipfile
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
    if ext == "webp" and (len(content) < 12 or content[8:12] != b"WEBP"):
        raise ScoreOSError(
            "File contents do not match the '.webp' format.",
            code="invalid_file_signature",
            status_code=400,
        )

    mime_type = ALLOWED_EXTENSIONS[ext]
    digest = hashlib.sha256(content).hexdigest()
    return safe_name, ext, mime_type, digest


def safe_media_type(path: Path) -> str:
    """Content-Type strictly from our allow-list, never from the uploader."""
    return ALLOWED_EXTENSIONS.get(extract_extension(path.name), "application/octet-stream")


async def read_upload_limited(upload, max_bytes: int, chunk_size: int = 1024 * 1024) -> bytes:
    """Reads an UploadFile in bounded chunks so oversized uploads fail before exhausting RAM."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            max_mb = max(1, max_bytes // (1024 * 1024))
            raise ScoreOSError(
                f"File exceeds the {max_mb} MB upload limit.",
                code="file_too_large",
                status_code=413,
            )
        chunks.append(chunk)
    return b"".join(chunks)


def check_zip_bomb(file_path: Path, max_uncompressed_bytes: int = 250 * 1024 * 1024) -> None:
    """Rejects Office ZIP archives whose expanded size exceeds a safe local ceiling."""
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            total = sum(info.file_size for info in zf.infolist())
            if total > max_uncompressed_bytes:
                raise ScoreOSError(
                    "Archive expands beyond the safe processing limit.",
                    code="archive_too_large",
                    status_code=400,
                )
    except zipfile.BadZipFile:
        raise ScoreOSError(
            f"'{file_path.name}' is not a valid archive.",
            code="invalid_file_signature",
            status_code=400,
        ) from None


def resolve_safe_child(base_dir: Path, relative_path: str) -> Path:
    """Prevents path traversal outside ``base_dir``."""
    resolved_base = base_dir.resolve()
    candidate = (resolved_base / relative_path).resolve()
    if resolved_base != candidate and resolved_base not in candidate.parents:
        raise ScoreOSError("Invalid file path.", code="path_traversal_blocked", status_code=400)
    return candidate
