from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path
from typing import Any

from app.document_processing.ocr.provider import OCRProvider
from app.document_processing.parsers.base import (
    ParsedAsset,
    ParsedDocument,
    ParsedPage,
    table_rows_to_markdown,
)
from app.document_processing.parsers.page_renderer import (
    convert_office_to_pdf_if_available,
    render_page_content_to_png,
    run_vision_on_page_images,
)
from app.document_processing.parsers.pdf_parser import parse_pdf

logger = logging.getLogger(__name__)


def _try_libreoffice_vision(
    file_path: Path,
    *,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    ocr_provider: OCRProvider,
    on_progress: Any,
    vision_ocr_fn: Any,
    cancel_event: Any,
    vision_max_workers: int,
) -> ParsedDocument | None:
    if vision_ocr_fn is None:
        return None
    tmp_dir = assets_dir / document_id / "_office_pdf"
    pdf_path = convert_office_to_pdf_if_available(file_path, tmp_dir)
    if pdf_path is None:
        return None
    try:
        return parse_pdf(
            pdf_path,
            document_id=document_id,
            data_dir=data_dir,
            assets_dir=assets_dir,
            ocr_provider=ocr_provider,
            on_progress=on_progress,
            vision_ocr_fn=vision_ocr_fn,
            force_vision_all_pages=True,
            smart_vision_hybrid=False,
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def parse_docx(
    file_path: Path,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    ocr_provider: OCRProvider | None = None,
    on_progress: Any = None,
    vision_ocr_fn: Any = None,
    cancel_event: Any = None,
    vision_max_workers: int = 3,
) -> ParsedDocument:
    import docx
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    from app.document_processing.ocr.provider import UnavailableOCRProvider

    # Preferred fidelity path when LibreOffice is installed: convert DOCX -> PDF -> PNGs -> Vision AI
    lo_res = _try_libreoffice_vision(
        file_path,
        document_id=document_id,
        data_dir=data_dir,
        assets_dir=assets_dir,
        ocr_provider=ocr_provider or UnavailableOCRProvider(),
        on_progress=on_progress,
        vision_ocr_fn=vision_ocr_fn,
        cancel_event=cancel_event,
        vision_max_workers=vision_max_workers,
    )
    if lo_res is not None:
        return lo_res

    doc = docx.Document(str(file_path))
    doc_assets_dir = assets_dir / document_id
    doc_assets_dir.mkdir(parents=True, exist_ok=True)

    # Extract embedded images first so Pillow renderer can draw them onto page images for Vision AI
    assets: list[ParsedAsset] = []
    embedded_paths: list[Path] = []
    img_idx = 0
    for rel in doc.part.rels.values():
        if "image" in str(rel.reltype) and img_idx < 30:
            try:
                part = rel.target_part
                blob = part.blob
                ctype = getattr(part, "content_type", "image/png")
                ext = ctype.split("/")[-1].replace("jpeg", "jpg")
                if ext not in ("png", "jpg", "webp", "gif"):
                    continue
                img_idx += 1
                out_path = doc_assets_dir / f"docx_img{img_idx}.{ext}"
                out_path.write_bytes(blob)
                embedded_paths.append(out_path)
                assets.append(
                    ParsedAsset(
                        page_number=1,
                        asset_type="image",
                        relative_path=out_path.relative_to(data_dir).as_posix(),
                        mime_type=ctype,
                        caption=f"Embedded image {img_idx}",
                    )
                )
            except Exception as exc:
                logger.debug("DOCX image skipped: %s", exc)

    sections: list[tuple[str | None, list[str], list[dict[str, Any]], list[list[list[str]]]]] = []
    current_title: str | None = None
    current_lines: list[str] = []
    current_tables: list[dict[str, Any]] = []
    current_raw_tables: list[list[list[str]]] = []

    def flush() -> None:
        nonlocal current_lines, current_tables, current_raw_tables
        if current_lines or current_tables:
            sections.append((current_title, current_lines, current_tables, current_raw_tables))
            current_lines = []
            current_tables = []
            current_raw_tables = []

    table_counter = 0
    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name if para.style else "") or ""
            if style_name.lower().startswith("heading"):
                if current_lines or current_tables:
                    flush()
                current_title = text[:200]
                current_lines.append(f"## {text}")
            else:
                current_lines.append(text)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
            md = table_rows_to_markdown(rows)
            if md:
                table_counter += 1
                current_tables.append({"index": table_counter, "rows": len(rows), "markdown": md})
                current_raw_tables.append(rows)
                if vision_ocr_fn is None:
                    current_lines.append(md)
    flush()

    if not sections:
        sections.append((file_path.stem, [""], [], []))

    pages: list[ParsedPage] = []
    warnings: list[str] = []
    vision_jobs: list[tuple[int, int, Path, int]] = []
    for idx, (title, lines, tables, raw_tables) in enumerate(sections, start=1):
        t_start = time.monotonic()
        render_target = doc_assets_dir / f"vision_p{idx}.png"
        preview_target = doc_assets_dir / f"preview_p{idx}.png" if idx <= 40 else None
        # Attach embedded images onto the final page if no LibreOffice pagination map is available
        page_imgs = embedded_paths if idx == len(sections) else []
        _, saved_prev = render_page_content_to_png(
            title=title,
            lines=[l for l in lines if not l.startswith("## ")],
            tables=raw_tables,
            embedded_image_paths=page_imgs,
            out_path=render_target,
            preview_path=preview_target,
            slide_mode=False,
        )
        preview_rel = saved_prev.relative_to(data_dir).as_posix() if saved_prev else None
        if vision_ocr_fn is not None:
            vision_jobs.append((len(pages), idx, render_target, int((time.monotonic() - t_start) * 1000)))
            pages.append(
                ParsedPage(
                    page_number=idx,
                    section_title=title,
                    text_content="",
                    tables=tables,
                    preview_relative_path=preview_rel,
                    extraction_method="vision",
                    has_images=bool(page_imgs),
                    has_tables=len(tables) > 0,
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                )
            )
        else:
            render_target.unlink(missing_ok=True)
            pages.append(
                ParsedPage(
                    page_number=idx,
                    section_title=title,
                    text_content="\n\n".join(lines),
                    tables=tables,
                    preview_relative_path=preview_rel,
                    extraction_method="docx",
                    has_images=bool(page_imgs),
                    has_tables=len(tables) > 0,
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                )
            )

    ocr_used = False
    ocr_engine_used: str | None = None
    if vision_jobs and vision_ocr_fn is not None:
        ocr_used, ocr_engine_used = run_vision_on_page_images(
            vision_jobs,
            pages=pages,
            vision_ocr_fn=vision_ocr_fn,
            warnings=warnings,
            on_progress=on_progress,
            total_pages=len(pages),
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )

    core = doc.core_properties
    meta = {
        k: v
        for k, v in {
            "title": core.title,
            "author": core.author,
            "subject": core.subject,
            "sections": len(pages),
            "renderer": "pillow_vision" if vision_ocr_fn is not None else "pillow_preview",
        }.items()
        if v
    }
    return ParsedDocument(
        pages=pages,
        assets=assets,
        metadata=meta,
        warnings=warnings,
        ocr_used=ocr_used,
        ocr_engine=ocr_engine_used,
    )


def parse_pptx(
    file_path: Path,
    document_id: str,
    data_dir: Path,
    assets_dir: Path,
    ocr_provider: OCRProvider | None = None,
    on_progress: Any = None,
    vision_ocr_fn: Any = None,
    cancel_event: Any = None,
    vision_max_workers: int = 3,
) -> ParsedDocument:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from app.document_processing.ocr.provider import UnavailableOCRProvider

    lo_res = _try_libreoffice_vision(
        file_path,
        document_id=document_id,
        data_dir=data_dir,
        assets_dir=assets_dir,
        ocr_provider=ocr_provider or UnavailableOCRProvider(),
        on_progress=on_progress,
        vision_ocr_fn=vision_ocr_fn,
        cancel_event=cancel_event,
        vision_max_workers=vision_max_workers,
    )
    if lo_res is not None:
        return lo_res

    prs = Presentation(str(file_path))
    doc_assets_dir = assets_dir / document_id
    doc_assets_dir.mkdir(parents=True, exist_ok=True)

    pages: list[ParsedPage] = []
    assets: list[ParsedAsset] = []
    warnings: list[str] = []
    vision_jobs: list[tuple[int, int, Path, int]] = []
    img_idx = 0

    for slide_num, slide in enumerate(prs.slides, start=1):
        t_start = time.monotonic()
        blocks: list[str] = []
        render_lines: list[str] = []
        tables: list[dict[str, Any]] = []
        raw_tables: list[list[list[str]]] = []
        slide_imgs: list[Path] = []
        slide_title: str | None = None
        has_images = False

        if slide.shapes.title and slide.shapes.title.text.strip():
            slide_title = slide.shapes.title.text.strip()[:200]
            blocks.append(f"## Slide {slide_num}: {slide_title}")

        for shape in slide.shapes:
            if shape == slide.shapes.title:
                continue
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    blocks.append(txt)
                    render_lines.extend(txt.splitlines())
            if shape.has_table:
                rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                md = table_rows_to_markdown(rows)
                if md:
                    tables.append({"index": len(tables) + 1, "rows": len(rows), "markdown": md})
                    raw_tables.append(rows)
                    blocks.append(md)
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE and img_idx < 40:
                try:
                    has_images = True
                    img = shape.image
                    ext = img.ext.lower().replace("jpeg", "jpg")
                    if ext in ("png", "jpg", "webp"):
                        img_idx += 1
                        out_path = doc_assets_dir / f"slide{slide_num}_img{img_idx}.{ext}"
                        out_path.write_bytes(img.blob)
                        slide_imgs.append(out_path)
                        assets.append(
                            ParsedAsset(
                                page_number=slide_num,
                                asset_type="image",
                                relative_path=out_path.relative_to(data_dir).as_posix(),
                                mime_type=img.content_type or f"image/{ext}",
                                caption=f"Slide {slide_num} visual",
                            )
                        )
                except Exception as exc:
                    logger.debug("PPTX image skipped on slide %d: %s", slide_num, exc)

        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                blocks.append(f"**Speaker Notes:** {notes}")
                render_lines.append("")
                render_lines.append(f"Speaker Notes: {notes}")

        render_target = doc_assets_dir / f"vision_p{slide_num}.png"
        preview_target = doc_assets_dir / f"preview_p{slide_num}.png" if slide_num <= 40 else None
        _, saved_prev = render_page_content_to_png(
            title=f"Slide {slide_num}: {slide_title}" if slide_title else f"Slide {slide_num}",
            lines=render_lines,
            tables=raw_tables,
            embedded_image_paths=slide_imgs,
            out_path=render_target,
            preview_path=preview_target,
            slide_mode=True,
        )
        preview_rel = saved_prev.relative_to(data_dir).as_posix() if saved_prev else None

        if vision_ocr_fn is not None:
            vision_jobs.append((len(pages), slide_num, render_target, int((time.monotonic() - t_start) * 1000)))
            pages.append(
                ParsedPage(
                    page_number=slide_num,
                    section_title=slide_title or f"Slide {slide_num}",
                    text_content="",
                    tables=tables,
                    preview_relative_path=preview_rel,
                    extraction_method="vision",
                    has_images=has_images,
                    has_tables=len(tables) > 0,
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                )
            )
        else:
            render_target.unlink(missing_ok=True)
            pages.append(
                ParsedPage(
                    page_number=slide_num,
                    section_title=slide_title or f"Slide {slide_num}",
                    text_content="\n\n".join(blocks).strip(),
                    tables=tables,
                    preview_relative_path=preview_rel,
                    extraction_method="pptx",
                    has_images=has_images,
                    has_tables=len(tables) > 0,
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                )
            )

    ocr_used = False
    ocr_engine_used: str | None = None
    if vision_jobs and vision_ocr_fn is not None:
        ocr_used, ocr_engine_used = run_vision_on_page_images(
            vision_jobs,
            pages=pages,
            vision_ocr_fn=vision_ocr_fn,
            warnings=warnings,
            on_progress=on_progress,
            total_pages=len(pages),
            cancel_event=cancel_event,
            vision_max_workers=vision_max_workers,
        )

    core = prs.core_properties
    meta = {
        k: v
        for k, v in {
            "title": core.title,
            "author": core.author,
            "slides": len(pages),
            "renderer": "pillow_vision" if vision_ocr_fn is not None else "pillow_preview",
        }.items()
        if v
    }
    return ParsedDocument(
        pages=pages,
        assets=assets,
        metadata=meta,
        warnings=warnings,
        ocr_used=ocr_used,
        ocr_engine=ocr_engine_used,
    )
