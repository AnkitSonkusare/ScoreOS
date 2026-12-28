"""Universal resource-to-image renderer and parallel Vision AI runner.

ScoreOS routes every page of every uploaded resource (PDF, DOCX, PPTX, XLSX, CSV,
TXT, MD, images) to the configured Vision AI model as PNG page image(s).
PDFs render through pypdfium2; Office files optionally convert via LibreOffice
(``soffice``) when installed, and otherwise render cleanly via Pillow with no
external system dependencies required.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.document_processing.parsers.base import ParsedPage

logger = logging.getLogger(__name__)

# Cross-platform TrueType font search paths
_SANS_CANDIDATES = (
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/calibri.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)
_BOLD_CANDIDATES = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/calibrib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)
_MONO_CANDIDATES = (
    "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "/System/Library/Fonts/Menlo.ttc",
)


def _load_font(candidates: tuple[str, ...], size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def convert_office_to_pdf_if_available(file_path: Path, out_dir: Path, timeout_s: int = 90) -> Path | None:
    """Converts DOCX/PPTX/XLSX to PDF via LibreOffice headless when ``soffice`` is installed."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(file_path)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        if proc.returncode != 0:
            logger.warning("LibreOffice conversion failed for %s: %s", file_path.name, proc.stderr[:300])
            return None
        candidate = out_dir / f"{file_path.stem}.pdf"
        return candidate if candidate.is_file() and candidate.stat().st_size > 0 else None
    except Exception as exc:
        logger.debug("LibreOffice conversion skipped for %s: %s", file_path.name, exc)
        return None


def _wrap_line(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
    if not text.strip():
        return [""]
    words = text.split(" ")
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}".strip() if cur else w
        bbox = draw.textbbox((0, 0), trial, font=font)
        if (bbox[2] - bbox[0]) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def _draw_table(
    draw: ImageDraw.ImageDraw,
    rows: list[list[str]],
    *,
    x: int,
    y: int,
    width: int,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    bold_font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    max_y: int,
) -> int:
    if not rows:
        return y
    cols = max(len(r) for r in rows)
    col_w = max(80, width // max(1, cols))
    pad_x, pad_y = 10, 7
    row_h_min = 34
    for r_idx, row in enumerate(rows):
        padded = [str(c or "").replace("\n", " ").strip() for c in row] + [""] * max(0, cols - len(row))
        cell_lines: list[list[str]] = []
        fnt = bold_font if r_idx == 0 else font
        for cell in padded[:cols]:
            cell_lines.append(_wrap_line(draw, cell, fnt, col_w - pad_x * 2)[:3])
        max_lines = max(len(cl) for cl in cell_lines)
        row_h = max(row_h_min, max_lines * 24 + pad_y * 2)
        if y + row_h > max_y:
            break
        bg = (238, 242, 248) if r_idx == 0 else (255, 255, 255)
        draw.rectangle([x, y, x + col_w * cols, y + row_h], fill=bg, outline=(195, 203, 214), width=1)
        for c_idx in range(cols):
            cx = x + c_idx * col_w
            if c_idx > 0:
                draw.line([(cx, y), (cx, y + row_h)], fill=(195, 203, 214), width=1)
            ty = y + pad_y
            for line in cell_lines[c_idx]:
                draw.text((cx + pad_x, ty), line, fill=(18, 24, 38), font=fnt)
                ty += 24
        y += row_h
    return y + 14


def render_page_content_to_png(
    *,
    title: str | None,
    lines: list[str],
    tables: list[list[list[str]]] | None = None,
    embedded_image_paths: list[Path] | None = None,
    out_path: Path,
    preview_path: Path | None = None,
    slide_mode: bool = False,
) -> tuple[Path, Path | None]:
    """Renders structured text, tables, and embedded images into crisp PNG page image(s)."""
    width, height = (1600, 900) if slide_mode else (1240, 1754)
    margin_x = 76 if slide_mode else 72
    margin_y = 64 if slide_mode else 72
    content_w = width - margin_x * 2
    max_y = height - margin_y

    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)

    title_font = _load_font(_BOLD_CANDIDATES, 36 if slide_mode else 34)
    h2_font = _load_font(_BOLD_CANDIDATES, 26)
    body_font = _load_font(_SANS_CANDIDATES, 22 if slide_mode else 21)
    tbl_font = _load_font(_SANS_CANDIDATES, 18)
    tbl_bold = _load_font(_BOLD_CANDIDATES, 18)
    mono_font = _load_font(_MONO_CANDIDATES, 18)

    y = margin_y
    if title:
        for wrapped in _wrap_line(draw, title, title_font, content_w):
            if y + 46 > max_y:
                break
            draw.text((margin_x, y), wrapped, fill=(15, 23, 42), font=title_font)
            y += 44
        draw.line([(margin_x, y + 4), (width - margin_x, y + 4)], fill=(203, 213, 225), width=2)
        y += 22

    in_code = False
    for raw in lines:
        if y >= max_y - 24:
            break
        s = raw.rstrip()
        if s.strip().startswith("```"):
            in_code = not in_code
            continue
        if not s.strip():
            y += 12
            continue
        if in_code:
            for wl in _wrap_line(draw, s, mono_font, content_w - 20):
                if y + 26 > max_y:
                    break
                draw.text((margin_x + 12, y), wl, fill=(30, 41, 59), font=mono_font)
                y += 25
            continue
        if s.startswith("#"):
            clean_h = s.lstrip("#").strip()
            for wl in _wrap_line(draw, clean_h, h2_font, content_w):
                if y + 36 > max_y:
                    break
                draw.text((margin_x, y), wl, fill=(15, 23, 42), font=h2_font)
                y += 34
            y += 6
            continue
        for wl in _wrap_line(draw, s, body_font, content_w):
            if y + 30 > max_y:
                break
            draw.text((margin_x, y), wl, fill=(30, 41, 59), font=body_font)
            y += 29

    for tbl_rows in tables or []:
        if y >= max_y - 60:
            break
        y = _draw_table(
            draw,
            tbl_rows,
            x=margin_x,
            y=y + 8,
            width=content_w,
            font=tbl_font,
            bold_font=tbl_bold,
            max_y=max_y,
        )

    for emb_path in embedded_image_paths or []:
        if y >= max_y - 100 or not emb_path.is_file():
            break
        try:
            with Image.open(emb_path) as emb:
                emb_rgb = emb.convert("RGB")
                avail_h = max(80, max_y - y - 12)
                emb_rgb.thumbnail((content_w, min(avail_h, 520 if slide_mode else 460)))
                img.paste(emb_rgb, (margin_x, y + 8))
                y += emb_rgb.height + 20
        except Exception as exc:
            logger.debug("Embedded image paste skipped (%s): %s", emb_path.name, exc)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.suffix.lower() in (".jpg", ".jpeg"):
        img.save(out_path, format="JPEG", quality=82)
    else:
        img.save(out_path, format="PNG")
    saved_preview: Path | None = None
    if preview_path is not None:
        preview_img = img.copy()
        preview_img.thumbnail((920, 1280))
        if preview_path.suffix.lower() in (".jpg", ".jpeg"):
            preview_img.save(preview_path, format="JPEG", quality=78)
        else:
            preview_img.save(preview_path, format="PNG")
        saved_preview = preview_path
    return out_path, saved_preview


def paginate_text_lines(text: str, *, max_lines_per_page: int = 44) -> list[list[str]]:
    """Splits plain/Markdown text cleanly into visual page groups."""
    raw_lines = text.replace("\r\n", "\n").split("\n")
    if not raw_lines:
        return [[""]]
    pages: list[list[str]] = []
    cur: list[str] = []
    for line in raw_lines:
        # Rough wrap estimate at ~88 chars per line so dense paragraphs paginate cleanly
        est = max(1, (len(line) // 88) + 1)
        if cur and (len(cur) + est) > max_lines_per_page:
            pages.append(cur)
            cur = []
        cur.append(line)
    if cur:
        pages.append(cur)
    return pages or [[""]]


def run_vision_on_page_images(
    jobs: list[tuple[int, int, Path, int]],
    *,
    pages: list[ParsedPage],
    vision_fn: Any,
    warnings: list[str],
    on_progress: Any = None,
    total_pages: int = 0,
    cancel_event: Any = None,
    vision_max_workers: int = 6,
    fallback_texts: dict[int, str] | None = None,
    fallback_method: str = "pdf_text",
) -> tuple[bool, str | None]:
    """Runs Vision AI across rendered page images with automatic text fallback if Vision fails."""
    if not jobs or vision_fn is None:
        return False, None

    workers = max(1, min(int(vision_max_workers or 1), len(jobs)))
    completed_count = 0
    vision_used = False
    vision_engine_used: str | None = None
    t_total = total_pages or len(pages)
    state_lock = threading.Lock()

    def _emit_parsed_status(parsed_page_num: int) -> None:
        if not on_progress or t_total <= 0:
            return
        if completed_count >= t_total:
            msg = f"Parsed all {t_total} page(s) ({t_total}/{t_total})"
        else:
            msg = f"Parsed page {parsed_page_num} ({completed_count}/{t_total} done)"
        pct = 28 + int((completed_count / max(1, t_total)) * 32)
        try:
            on_progress(completed_count, t_total, message=msg, progress=pct)
        except TypeError:
            try:
                on_progress(completed_count, t_total)
            except Exception:
                pass
        except Exception:
            pass

    def _run_one(item: tuple[int, int, Path, int]):
        list_idx, pnum, img_path, prep_ms = item
        if cancel_event is not None and cancel_event.is_set():
            return list_idx, pnum, img_path, prep_ms, None, 0
        t_v = time.monotonic()
        try:
            res = vision_fn(img_path)
            return list_idx, pnum, img_path, prep_ms, res, int((time.monotonic() - t_v) * 1000)
        finally:
            try:
                img_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _apply(list_idx: int, pnum: int, prep_ms: int, vision_res: Any, vision_ms: int) -> None:
        nonlocal vision_used, vision_engine_used, completed_count
        with state_lock:
            completed_count += 1
        pg = pages[list_idx]
        pg.duration_ms = prep_ms + vision_ms
        if vision_res is None:
            return
        if vision_res.text:
            pg.text_content = vision_res.text
            pg.extraction_method = "vision"
            pg.ocr_confidence = vision_res.confidence
            pg.error_message = None
            vision_used = True
            vision_engine_used = vision_res.engine
            if vision_res.warning:
                note = f"Page {pnum}: {vision_res.warning}"
                if note not in warnings:
                    warnings.append(note)
        else:
            # Automatic fallback to direct extracted text when Vision AI is unavailable / fails
            fb_text = (fallback_texts or {}).get(list_idx, "").strip()
            if fb_text:
                pg.text_content = fb_text
                pg.extraction_method = fallback_method
                pg.error_message = None
                note = (
                    f"Page {pnum}: Vision AI unavailable ({vision_res.warning or 'empty response'}); "
                    "extracted embedded text directly."
                )
                if note not in warnings:
                    warnings.append(note)
            else:
                pg.extraction_method = "vision"
                if vision_res.warning:
                    pg.error_message = vision_res.warning
                    if vision_res.warning not in " ".join(warnings):
                        warnings.append(f"Page {pnum}: {vision_res.warning}")
        _emit_parsed_status(pnum)

    def _cleanup_leftovers() -> None:
        for _, _, leftover_path, _ in jobs:
            try:
                leftover_path.unlink(missing_ok=True)
            except OSError:
                pass

    if workers == 1:
        for item in jobs:
            if cancel_event is not None and cancel_event.is_set():
                _cleanup_leftovers()
                raise InterruptedError("Stopped by user")
            list_idx, pnum, _path, prep_ms, vision_res, vision_ms = _run_one(item)
            _apply(list_idx, pnum, prep_ms, vision_res, vision_ms)
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_run_one, item) for item in jobs]
            for fut in as_completed(futs):
                if cancel_event is not None and cancel_event.is_set():
                    for pending_fut in futs:
                        pending_fut.cancel()
                    _cleanup_leftovers()
                    raise InterruptedError("Stopped by user")
                list_idx, pnum, _path, prep_ms, vision_res, vision_ms = fut.result()
                _apply(list_idx, pnum, prep_ms, vision_res, vision_ms)

    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Stopped by user")

    return vision_used, vision_engine_used
