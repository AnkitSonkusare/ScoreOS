"""Vision-first PDF parser powered by pypdfium2 (PDFium).

When a Vision model is configured, every page renders to PNG and goes to Vision AI.
If no Vision model is configured — or if Vision fails/is unavailable for a page —
ScoreOS automatically extracts embedded selectable PDF text via pypdfium2.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from app.document_processing.parsers.base import ParsedAsset, ParsedDocument, ParsedPage
from app.document_processing.parsers.page_renderer import run_vision_on_page_images

logger = logging.getLogger(__name__)


def _extract_page_text_pdfium(page: Any) -> str:
    textpage = None
    try:
        textpage = page.get_textpage()
        raw = textpage.get_text_range() or ""
        # Normalize PDFium CRLF line endings cleanly
        return raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    except Exception as exc:
        logger.debug("PDFium text fallback failed: %s", exc)
        return ""
    finally:
        if textpage is not None:
            try:
                textpage.close()
            except Exception:
                pass


def parse_pdf(
    file_path: Path,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    on_progress: Any = None,
    vision_fn: Any = None,
    cancel_event: Any = None,
    vision_max_workers: int = 6,
) -> ParsedDocument:
    """Renders PDF pages via pypdfium2 for Vision AI, with automatic PDFium text fallback."""
    import pypdfium2 as pdfium

    doc_assets_dir = assets_dir / document_id
    doc_assets_dir.mkdir(parents=True, exist_ok=True)

    pages: list[ParsedPage] = []
    assets: list[ParsedAsset] = []
    warnings: list[str] = []
    metadata: dict[str, Any] = {}
    pending_vision_jobs: list[tuple[int, int, Path, int]] = []
    fallback_texts: dict[int, str] = {}
    max_preview_pages = 40

    pdf = pdfium.PdfDocument(str(file_path))
    try:
        total_pages = len(pdf)
        metadata = {"page_count": total_pages, "renderer": "pypdfium2"}

        for idx in range(total_pages):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Stopped by user")
            page_num = idx + 1
            t_page_start = time.monotonic()
            if on_progress and (page_num == 1 or page_num % 2 == 0 or page_num == total_pages):
                try:
                    on_progress(
                        page_num,
                        total_pages,
                        message=f"Preparing page {page_num} of {total_pages}…",
                        progress=18 + int((page_num / max(1, total_pages)) * 10),
                    )
                except TypeError:
                    try:
                        on_progress(page_num, total_pages)
                    except Exception:
                        pass
                except Exception:
                    pass

            page_error: str | None = None
            preview_rel: str | None = None
            extraction_method = "vision" if vision_fn is not None else "pdf_text"
            text = ""

            page = pdf[idx]
            try:
                # Always extract embedded text as instant fallback (used if Vision is absent or fails)
                embedded_text = _extract_page_text_pdfium(page)
                if embedded_text:
                    fallback_texts[len(pages)] = embedded_text

                # Single-pass render: size directly to Vision's 1280px cap and save fast JPEG (no PNG->resize->JPEG round-trip!)
                pw, ph = page.get_size()
                max_pt = max(float(pw or 1.0), float(ph or 1.0), 1.0)
                if vision_fn is not None:
                    render_scale = min(2.0, 1280.0 / max_pt)
                else:
                    render_scale = min(1.2, 920.0 / max_pt)
                render_scale = max(0.5, render_scale)

                if vision_fn is not None or page_num <= max_preview_pages:
                    bitmap = page.render(scale=render_scale)
                    try:
                        pil_img = bitmap.to_pil().convert("RGB")
                        if vision_fn is not None:
                            vision_target = doc_assets_dir / f"vision_p{page_num}.jpg"
                            pil_img.save(vision_target, format="JPEG", quality=82)
                            pending_vision_jobs.append(
                                (
                                    len(pages),
                                    page_num,
                                    vision_target,
                                    int((time.monotonic() - t_page_start) * 1000),
                                )
                            )
                        if page_num <= max_preview_pages:
                            try:
                                prev_img = pil_img
                                if max(pil_img.width, pil_img.height) > 920:
                                    prev_img = pil_img.copy()
                                    prev_img.thumbnail((920, 920))
                                preview_path = doc_assets_dir / f"preview_p{page_num}.jpg"
                                prev_img.save(preview_path, format="JPEG", quality=78)
                                preview_rel = preview_path.relative_to(data_dir).as_posix()
                                assets.append(
                                    ParsedAsset(
                                        page_number=page_num,
                                        asset_type="page_preview",
                                        relative_path=preview_rel,
                                        mime_type="image/jpeg",
                                        width=prev_img.width,
                                        height=prev_img.height,
                                        caption=f"Page {page_num} preview",
                                    )
                                )
                            except Exception as pex:
                                logger.debug("Preview save failed on page %d: %s", page_num, pex)
                    finally:
                        bitmap.close()

                if vision_fn is None:
                    text = embedded_text
                    if not text:
                        page_error = "No selectable text found and no Vision model configured."
            except Exception as exc:
                logger.warning("Failed processing page %d of %s: %s", page_num, file_path.name, exc)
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

    vision_used = False
    vision_engine_used: str | None = None
    if pending_vision_jobs and vision_fn is not None:
        vision_used, vision_engine_used = run_vision_on_page_images(
            pending_vision_jobs,
            pages=pages,
            vision_fn=vision_fn,
            warnings=warnings,
            on_progress=on_progress,
            total_pages=len(pages),
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
            fallback_texts=fallback_texts,
            fallback_method="pdf_text",
        )
    elif vision_fn is None:
        if any(p.text_content.strip() for p in pages):
            warnings.append(
                "No Vision model configured — extracted embedded PDF text directly. "
                "Add a Vision model in Settings → AI Providers to read diagrams, equations, or scanned pages."
            )
        elif pages:
            warnings.append(
                "No selectable text found in this PDF and no Vision model is configured. "
                "Add a Vision model in Settings → AI Providers to read scanned pages."
            )

    return ParsedDocument(
        pages=pages,
        assets=assets,
        metadata=metadata,
        warnings=warnings,
        ocr_used=vision_used,
        ocr_engine=vision_engine_used,
    )
