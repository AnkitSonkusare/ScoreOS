"""Vision-first PDF renderer powered by pypdfium2 (PDFium).

Every page of a PDF is rendered to a full-color PNG image and sent to the configured
Vision AI model. No native PDF text scraping library is used.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from app.document_processing.ocr.provider import OCRProvider, is_docling_available
from app.document_processing.parsers.base import ParsedAsset, ParsedDocument, ParsedPage
from app.document_processing.parsers.page_renderer import run_vision_on_page_images

logger = logging.getLogger(__name__)


def parse_pdf(
    file_path: Path,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    ocr_provider: OCRProvider,
    enable_docling: bool = False,
    on_progress: Any = None,
    vision_ocr_fn: Any = None,
    force_vision_all_pages: bool = True,
    smart_vision_hybrid: bool = False,
    cancel_event: Any = None,
    vision_max_workers: int = 3,
) -> ParsedDocument:
    """Renders every PDF page via pypdfium2 and sends ALL pages to Vision AI."""
    import pypdfium2 as pdfium

    _ = (force_vision_all_pages, smart_vision_hybrid)  # Always Vision for all pages
    doc_assets_dir = assets_dir / document_id
    doc_assets_dir.mkdir(parents=True, exist_ok=True)

    pages: list[ParsedPage] = []
    assets: list[ParsedAsset] = []
    warnings: list[str] = []
    metadata: dict[str, Any] = {}
    pending_vision_jobs: list[tuple[int, int, Path, int]] = []
    max_preview_pages = 40

    pdf = pdfium.PdfDocument(str(file_path))
    try:
        total_pages = len(pdf)
        metadata = {"page_count": total_pages, "renderer": "pypdfium2"}
        if enable_docling and is_docling_available():
            metadata["docling_available"] = True

        if vision_ocr_fn is None and not ocr_provider.is_available:
            warnings.append(
                "No Vision model configured. ScoreOS sends every page as an image to Vision AI — "
                "assign a Vision/Image model in Settings → AI Providers."
            )

        for idx in range(total_pages):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Stopped by user")
            page_num = idx + 1
            t_page_start = time.monotonic()
            if on_progress and (page_num == 1 or page_num % 2 == 0 or page_num == total_pages):
                try:
                    on_progress(page_num, total_pages)
                except Exception:
                    pass

            page_error: str | None = None
            preview_rel: str | None = None
            extraction_method = "vision" if vision_ocr_fn is not None else "vision_pending"
            text = ""
            ocr_conf: float | None = None

            page = pdf[idx]
            try:
                # Render preview thumbnail (scale=1.2 -> ~86-100 DPI)
                if page_num <= max_preview_pages:
                    try:
                        prev_bitmap = page.render(scale=1.2)
                        try:
                            prev_img = prev_bitmap.to_pil().convert("RGB")
                            preview_path = doc_assets_dir / f"preview_p{page_num}.png"
                            prev_img.save(preview_path, format="PNG")
                            preview_rel = preview_path.relative_to(data_dir).as_posix()
                            assets.append(
                                ParsedAsset(
                                    page_number=page_num,
                                    asset_type="page_preview",
                                    relative_path=preview_rel,
                                    mime_type="image/png",
                                    width=prev_img.width,
                                    height=prev_img.height,
                                    caption=f"Page {page_num} preview",
                                )
                            )
                        finally:
                            prev_bitmap.close()
                    except Exception as pex:
                        logger.debug("Preview render failed on page %d: %s", page_num, pex)

                # Render crisp full-color PNG (scale=2.0 -> ~144-150 DPI) for Vision AI
                if vision_ocr_fn is not None or ocr_provider.is_available:
                    vision_target = doc_assets_dir / f"vision_p{page_num}.png"
                    hi_bitmap = page.render(scale=2.0)
                    try:
                        hi_img = hi_bitmap.to_pil().convert("RGB")
                        hi_img.save(vision_target, format="PNG")
                    finally:
                        hi_bitmap.close()

                    if vision_ocr_fn is not None:
                        pending_vision_jobs.append(
                            (
                                len(pages),
                                page_num,
                                vision_target,
                                int((time.monotonic() - t_page_start) * 1000),
                            )
                        )
                    else:
                        ocr_res = ocr_provider.extract_text(vision_target)
                        try:
                            vision_target.unlink(missing_ok=True)
                        except OSError:
                            pass
                        if ocr_res.text:
                            text = ocr_res.text
                            extraction_method = "ocr"
                            ocr_conf = ocr_res.confidence
                        elif ocr_res.warning:
                            page_error = ocr_res.warning
                else:
                    page_error = "No Vision model configured."
            except Exception as exc:
                logger.warning("Failed rendering page %d of %s: %s", page_num, file_path.name, exc)
                page_error = str(exc)
                warnings.append(f"Page {page_num} render error: {exc}")
            finally:
                try:
                    page.close()
                except Exception:
                    pass

            pages.append(
                ParsedPage(
                    page_number=page_num,
                    text_content=text,
                    preview_relative_path=preview_rel,
                    extraction_method=extraction_method,
                    ocr_confidence=ocr_conf,
                    has_images=True,
                    has_tables=False,
                    error_message=page_error,
                    duration_ms=int((time.monotonic() - t_page_start) * 1000),
                )
            )
    finally:
        try:
            pdf.close()
        except Exception:
            pass

    ocr_used = False
    ocr_engine_used: str | None = None
    if pending_vision_jobs and vision_ocr_fn is not None:
        ocr_used, ocr_engine_used = run_vision_on_page_images(
            pending_vision_jobs,
            pages=pages,
            vision_ocr_fn=vision_ocr_fn,
            warnings=warnings,
            on_progress=on_progress,
            total_pages=len(pages),
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )

    if len(pages) > 0 and all(len(p.text_content.strip()) == 0 for p in pages) and vision_ocr_fn is None:
        if not any("No Vision model configured" in w for w in warnings):
            warnings.append(
                "No Vision model configured. Configure a Vision model in Settings → AI Providers to read pages."
            )

    return ParsedDocument(
        pages=pages,
        assets=assets,
        metadata=metadata,
        warnings=warnings,
        ocr_used=ocr_used,
        ocr_engine=ocr_engine_used,
    )
