from __future__ import annotations

import logging
import time
from pathlib import Path

from app.document_processing.ocr.provider import OCRProvider
from app.document_processing.parsers.base import ParsedAsset, ParsedDocument, ParsedPage

logger = logging.getLogger(__name__)


def parse_image(
    file_path: Path,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    ocr_provider: OCRProvider,
    vision_ocr_fn: object = None,
) -> ParsedDocument:
    """Saves a full-color PNG preview and routes the image directly to Vision AI."""
    import cv2
    import numpy as np
    from PIL import Image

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

    ocr_input = file_path
    temp_enhanced: Path | None = None
    if not callable(vision_ocr_fn) and ocr_provider.is_available:
        try:
            img_np = cv2.imdecode(np.fromfile(str(file_path), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if img_np is not None and float(np.std(img_np)) < 45:
                clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
                enhanced = clahe.apply(img_np)
                ok, encoded = cv2.imencode(".png", enhanced)
                if ok:
                    temp_enhanced = doc_assets_dir / "_ocr_enhanced.png"
                    temp_enhanced.write_bytes(encoded.tobytes())
                    ocr_input = temp_enhanced
        except Exception as exc:
            logger.debug("OpenCV preprocessing skipped for %s: %s", file_path.name, exc)

    if callable(vision_ocr_fn):
        ocr_res = vision_ocr_fn(ocr_input)
    else:
        ocr_res = ocr_provider.extract_text(ocr_input)
    if temp_enhanced is not None:
        temp_enhanced.unlink(missing_ok=True)

    warnings: list[str] = []
    if ocr_res.warning:
        warnings.append(ocr_res.warning)
    elif not ocr_res.text:
        warnings.append(
            "No Vision model configured. Configure a Vision model in Settings → AI Providers to read images."
            if not callable(vision_ocr_fn)
            else "Vision AI returned no readable text for this image."
        )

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
    method = "vision" if callable(vision_ocr_fn) else ("image_ocr" if ocr_res.available else "vision_pending")
    return ParsedDocument(
        pages=[
            ParsedPage(
                page_number=1,
                section_title=file_path.stem,
                text_content=ocr_res.text,
                preview_relative_path=preview_rel,
                extraction_method=method,
                ocr_confidence=ocr_res.confidence,
                has_images=True,
                duration_ms=int((time.monotonic() - t_start) * 1000),
            )
        ],
        assets=assets,
        metadata={"width": width, "height": height, "format": img_format},
        warnings=warnings,
        ocr_used=bool(ocr_res.available and ocr_res.text),
        ocr_engine=ocr_res.engine if ocr_res.available else None,
    )
