from __future__ import annotations

import csv
import io
import re
import time
from pathlib import Path
from typing import Any

from app.document_processing.parsers.base import ParsedDocument, ParsedPage, table_rows_to_markdown
from app.document_processing.parsers.page_renderer import (
    render_page_content_to_png,
    run_vision_on_page_images,
)


def _read_text_with_fallback(file_path: Path) -> str:
    raw = file_path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _render_and_maybe_vision(
    page_specs: list[dict[str, Any]],
    *,
    document_id: str | None,
    data_dir: Path | None,
    assets_dir: Path | None,
    on_progress: Any,
    vision_ocr_fn: Any,
    cancel_event: Any,
    vision_max_workers: int,
    fallback_method: str,
    metadata: dict[str, Any],
    warnings: list[str],
) -> ParsedDocument:
    pages: list[ParsedPage] = []
    vision_jobs: list[tuple[int, int, Path, int]] = []
    doc_assets_dir = (assets_dir / document_id) if (assets_dir and document_id) else None
    if doc_assets_dir:
        doc_assets_dir.mkdir(parents=True, exist_ok=True)

    for idx, spec in enumerate(page_specs, start=1):
        t_start = time.monotonic()
        preview_rel: str | None = None
        render_target: Path | None = None
        if doc_assets_dir and data_dir:
            render_target = doc_assets_dir / f"vision_p{idx}.png"
            preview_target = doc_assets_dir / f"preview_p{idx}.png" if idx <= 40 else None
            _, saved_prev = render_page_content_to_png(
                title=spec.get("title"),
                lines=spec.get("lines") or [],
                tables=spec.get("raw_tables") or None,
                out_path=render_target,
                preview_path=preview_target,
                slide_mode=False,
            )
            if saved_prev:
                preview_rel = saved_prev.relative_to(data_dir).as_posix()

        if vision_ocr_fn is not None and render_target is not None:
            vision_jobs.append((len(pages), idx, render_target, int((time.monotonic() - t_start) * 1000)))
            pages.append(
                ParsedPage(
                    page_number=idx,
                    section_title=spec.get("section_title"),
                    text_content="",
                    tables=spec.get("tables") or [],
                    preview_relative_path=preview_rel,
                    extraction_method="vision",
                    has_tables=bool(spec.get("tables")),
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                )
            )
        else:
            if render_target is not None:
                render_target.unlink(missing_ok=True)
            pages.append(
                ParsedPage(
                    page_number=idx,
                    section_title=spec.get("section_title"),
                    text_content=spec.get("fallback_text") or "",
                    tables=spec.get("tables") or [],
                    preview_relative_path=preview_rel,
                    extraction_method=fallback_method,
                    has_tables=bool(spec.get("tables")),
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

    return ParsedDocument(
        pages=pages,
        metadata=metadata,
        warnings=warnings,
        ocr_used=ocr_used,
        ocr_engine=ocr_engine_used,
    )


def parse_plain_text(
    file_path: Path,
    is_markdown: bool = False,
    *,
    document_id: str | None = None,
    data_dir: Path | None = None,
    assets_dir: Path | None = None,
    on_progress: Any = None,
    vision_ocr_fn: Any = None,
    cancel_event: Any = None,
    vision_max_workers: int = 3,
) -> ParsedDocument:
    """Extracts TXT/MD directly as UTF-8 text (zero Vision API calls, exact code/LaTeX preserved)."""
    _ = (document_id, data_dir, assets_dir, on_progress, vision_ocr_fn, cancel_event, vision_max_workers)
    t_start = time.monotonic()
    content = _read_text_with_fallback(file_path).strip()
    pages: list[ParsedPage] = []

    if not is_markdown:
        pages.append(
            ParsedPage(
                page_number=1,
                section_title=file_path.stem,
                text_content=content,
                extraction_method="plain_text",
                duration_ms=int((time.monotonic() - t_start) * 1000),
            )
        )
        meta: dict[str, Any] = {"chars": len(content), "pages": 1}
    else:
        parts = re.split(r"(?=^#{1,2}\s+)", content, flags=re.MULTILINE)
        for part in parts:
            cleaned = part.strip()
            if not cleaned:
                continue
            first_line = cleaned.splitlines()[0]
            heading = first_line.lstrip("#").strip()[:200] if first_line.startswith("#") else file_path.stem
            pages.append(
                ParsedPage(
                    page_number=len(pages) + 1,
                    section_title=heading,
                    text_content=cleaned,
                    extraction_method="plain_text",
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                )
            )
        if not pages:
            pages.append(
                ParsedPage(
                    page_number=1,
                    section_title=file_path.stem,
                    text_content="",
                    extraction_method="plain_text",
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                )
            )
        meta = {"chars": len(content), "sections": len(pages)}

    return ParsedDocument(pages=pages, metadata=meta)


def _rows_to_chunked_markdown(rows: list[list[Any]], rows_per_block: int = 40) -> str:
    """Splits large tables into readable chunks while repeating the column header row in every block."""
    if not rows:
        return ""
    if len(rows) <= rows_per_block + 1:
        return table_rows_to_markdown(rows)
    header = rows[0]
    blocks: list[str] = []
    for start in range(1, len(rows), rows_per_block):
        chunk_rows = [header, *rows[start : start + rows_per_block]]
        md = table_rows_to_markdown(chunk_rows)
        if md:
            blocks.append(md)
    return "\n\n".join(blocks)


def _paginate_table_rows(rows: list[list[Any]], rows_per_page: int = 28) -> list[list[list[str]]]:
    if not rows:
        return []
    str_rows = [[str(c or "").strip() for c in r] for r in rows]
    if len(str_rows) <= rows_per_page + 1:
        return [str_rows]
    header = str_rows[0]
    pages: list[list[list[str]]] = []
    for start in range(1, len(str_rows), rows_per_page):
        pages.append([header, *str_rows[start : start + rows_per_page]])
    return pages


def parse_csv(
    file_path: Path,
    *,
    document_id: str | None = None,
    data_dir: Path | None = None,
    assets_dir: Path | None = None,
    on_progress: Any = None,
    vision_ocr_fn: Any = None,
    cancel_event: Any = None,
    vision_max_workers: int = 3,
) -> ParsedDocument:
    text = _read_text_with_fallback(file_path)
    reader = csv.reader(io.StringIO(text))
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    capped = rows[:1000]
    warnings: list[str] = []
    if len(rows) > 1000:
        warnings.append(f"CSV indexed first 1,000 of {len(rows)} rows for efficiency.")

    specs: list[dict[str, Any]] = []
    table_pages = _paginate_table_rows(capped) if vision_ocr_fn is not None else [capped]
    for p_idx, block_rows in enumerate(table_pages, start=1):
        md = _rows_to_chunked_markdown(block_rows) if vision_ocr_fn is None else table_rows_to_markdown(block_rows)
        tables = [{"index": 1, "rows": len(block_rows), "markdown": md}] if md else []
        specs.append(
            {
                "title": f"{file_path.stem}" + (f" (part {p_idx})" if len(table_pages) > 1 else ""),
                "section_title": file_path.stem,
                "lines": [],
                "raw_tables": [block_rows] if block_rows else [],
                "tables": tables,
                "fallback_text": md,
            }
        )
    if not specs:
        specs.append({"title": file_path.stem, "section_title": file_path.stem, "lines": [], "fallback_text": ""})

    return _render_and_maybe_vision(
        specs,
        document_id=document_id,
        data_dir=data_dir,
        assets_dir=assets_dir,
        on_progress=on_progress,
        vision_ocr_fn=vision_ocr_fn,
        cancel_event=cancel_event,
        vision_max_workers=vision_max_workers,
        fallback_method="spreadsheet",
        metadata={"row_count": len(rows)},
        warnings=warnings,
    )


def parse_xlsx(
    file_path: Path,
    *,
    document_id: str | None = None,
    data_dir: Path | None = None,
    assets_dir: Path | None = None,
    on_progress: Any = None,
    vision_ocr_fn: Any = None,
    cancel_event: Any = None,
    vision_max_workers: int = 3,
) -> ParsedDocument:
    import openpyxl

    wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
    specs: list[dict[str, Any]] = []
    warnings: list[str] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows: list[list[Any]] = []
            for row in ws.iter_rows(values_only=True):
                if any(val is not None and str(val).strip() != "" for val in row):
                    rows.append(list(row))
                if len(rows) >= 1000:
                    warnings.append(f"Sheet '{sheet_name}' indexed first 1,000 rows.")
                    break
            table_pages = _paginate_table_rows(rows) if (vision_ocr_fn is not None and rows) else [rows]
            for p_idx, block_rows in enumerate(table_pages, start=1):
                md = _rows_to_chunked_markdown(block_rows) if vision_ocr_fn is None else table_rows_to_markdown(block_rows)
                tables = [{"index": 1, "rows": len(block_rows), "markdown": md}] if md else []
                specs.append(
                    {
                        "title": f"Sheet: {sheet_name}" + (f" (part {p_idx})" if len(table_pages) > 1 else ""),
                        "section_title": sheet_name,
                        "lines": [] if block_rows else ["(empty sheet)"],
                        "raw_tables": [block_rows] if block_rows else [],
                        "tables": tables,
                        "fallback_text": f"## Sheet: {sheet_name}\n\n{md}" if md else f"## Sheet: {sheet_name} (empty)",
                    }
                )
    finally:
        wb.close()
    if not specs:
        specs.append({"title": file_path.stem, "section_title": file_path.stem, "lines": [], "fallback_text": ""})

    return _render_and_maybe_vision(
        specs,
        document_id=document_id,
        data_dir=data_dir,
        assets_dir=assets_dir,
        on_progress=on_progress,
        vision_ocr_fn=vision_ocr_fn,
        cancel_event=cancel_event,
        vision_max_workers=vision_max_workers,
        fallback_method="spreadsheet",
        metadata={"sheets": len(specs)},
        warnings=warnings,
    )
