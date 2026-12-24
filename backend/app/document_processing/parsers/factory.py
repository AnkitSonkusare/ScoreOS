from __future__ import annotations

from pathlib import Path

from app.core.exceptions import ScoreOSError
from app.document_processing.ocr.provider import OCRProvider
from app.document_processing.parsers.base import ParsedDocument
from app.document_processing.parsers.image_parser import parse_image
from app.document_processing.parsers.office_parser import parse_docx, parse_pptx
from app.document_processing.parsers.pdf_parser import parse_pdf
from app.document_processing.parsers.text_parser import parse_csv, parse_plain_text, parse_xlsx


def parse_document(
    *,
    file_path: Path,
    file_ext: str,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    ocr_provider: OCRProvider,
    enable_docling: bool = False,
    on_progress: object = None,
    vision_ocr_fn: object = None,
    force_vision_all_pages: bool = True,
    smart_vision_hybrid: bool = False,
    cancel_event: object = None,
    vision_max_workers: int = 3,
) -> ParsedDocument:
    ext = file_ext.lower().lstrip(".")
    if ext == "pdf":
        return parse_pdf(
            file_path,
            document_id=document_id,
            data_dir=data_dir,
            assets_dir=assets_dir,
            ocr_provider=ocr_provider,
            enable_docling=enable_docling,
            on_progress=on_progress,
            vision_ocr_fn=vision_ocr_fn,
            force_vision_all_pages=True,
            smart_vision_hybrid=False,
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )
    if ext == "docx":
        return parse_docx(
            file_path,
            document_id=document_id,
            data_dir=data_dir,
            assets_dir=assets_dir,
            ocr_provider=ocr_provider,
            on_progress=on_progress,
            vision_ocr_fn=vision_ocr_fn,
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )
    if ext == "pptx":
        return parse_pptx(
            file_path,
            document_id=document_id,
            data_dir=data_dir,
            assets_dir=assets_dir,
            ocr_provider=ocr_provider,
            on_progress=on_progress,
            vision_ocr_fn=vision_ocr_fn,
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )
    if ext == "txt":
        return parse_plain_text(file_path, is_markdown=False)
    if ext == "md":
        return parse_plain_text(file_path, is_markdown=True)
    if ext == "csv":
        return parse_csv(
            file_path,
            document_id=document_id,
            data_dir=data_dir,
            assets_dir=assets_dir,
            on_progress=on_progress,
            vision_ocr_fn=vision_ocr_fn,
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )
    if ext == "xlsx":
        return parse_xlsx(
            file_path,
            document_id=document_id,
            data_dir=data_dir,
            assets_dir=assets_dir,
            on_progress=on_progress,
            vision_ocr_fn=vision_ocr_fn,
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )
    if ext in ("png", "jpg", "jpeg", "webp"):
        return parse_image(
            file_path,
            document_id=document_id,
            data_dir=data_dir,
            assets_dir=assets_dir,
            ocr_provider=ocr_provider,
            vision_ocr_fn=vision_ocr_fn,
        )
    raise ScoreOSError(f"No parser registered for '.{ext}'", code="parser_missing", status_code=400)
