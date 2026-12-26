from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from PIL import Image

from app.document_processing.parsers.base import ParsedAsset, ParsedDocument, ParsedPage


def parse_image(
    file_path: Path,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    vision_fn: Any = None,
) -> ParsedDocument:
    """Saves a full-color PNG preview and reads the image via Vision AI."""
    t_start = time.monotonic()
    doc_assets_dir = assets_dir / document_id
    doc_assets_dir.mkdir(parents=True, exist_ok=True)

    with Image.open(file_path) as img:
        width, height = img.size
        img_format = (img.format or "PNG").lower()
        rgb = img.convert("RGB")
        preview_path = doc_assets_dir / "preview_p1.png"
        rgb.save(preview_path, format="PNG")
        preview_rel = preview_path.relative_to(data_dir).as_posix()

    warnings: list[str] = []
    text = ""
    vision_used = False
    vision_engine: str | None = None
    page_error: str | None = None

    if callable(vision_fn):
        res = vision_fn(file_path)
        text = res.text or ""
        if text:
            vision_used = True
            vision_engine = res.engine
        elif res.warning:
            page_error = res.warning
            warnings.append(res.warning)
        else:
            page_error = "Vision AI returned no readable text for this image."
            warnings.append(page_error)
    else:
        page_error = (
            "No Vision model configured. Raw image files require a Vision model — "
            "add one in Settings → AI Providers."
        )
        warnings.append(page_error)

    assets = [
        ParsedAsset(
            page_number=1,
            asset_type="page_preview",
            relative_path=preview_rel,
            mime_type="image/png",
            width=width,
            height=height,
            caption=file_path.name,
        )
    ]
    return ParsedDocument(
        pages=[
            ParsedPage(
                page_number=1,
                section_title=file_path.stem,
                text_content=text,
                preview_relative_path=preview_rel,
                extraction_method="vision" if callable(vision_fn) else "vision_pending",
                has_images=True,
                error_message=page_error,
                duration_ms=int((time.monotonic() - t_start) * 1000),
            )
        ],
        assets=assets,
        metadata={"width": width, "height": height, "format": img_format},
        warnings=warnings,
        ocr_used=vision_used,
        ocr_engine=vision_engine,
    )
