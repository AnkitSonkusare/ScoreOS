from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParsedAsset:
    page_number: int | None
    asset_type: str  # image | table_snapshot | diagram | page_preview
    relative_path: str  # relative to data/
    mime_type: str
    width: int | None = None
    height: int | None = None
    caption: str | None = None


@dataclass
class ParsedPage:
    page_number: int
    text_content: str
    extraction_method: str
    tables: list[dict[str, Any]] = field(default_factory=list)
    preview_relative_path: str | None = None
    ocr_confidence: float | None = None
    has_images: bool = False
    has_tables: bool = False
    error_message: str | None = None
    section_title: str | None = None
    duration_ms: int | None = None


@dataclass
class ParsedDocument:
    pages: list[ParsedPage]
    assets: list[ParsedAsset] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    ocr_used: bool = False
    ocr_engine: str | None = None

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def word_count(self) -> int:
        return sum(len(p.text_content.split()) for p in self.pages)


def table_rows_to_markdown(rows: list[list[Any]]) -> str:
    clean_rows: list[list[str]] = []
    for row in rows:
        if not row:
            continue
        clean_rows.append([str(cell or "").replace("\n", " ").strip() for cell in row])
    if not clean_rows:
        return ""
    col_count = max(len(r) for r in clean_rows)
    padded = [r + [""] * (col_count - len(r)) for r in clean_rows]
    header = "| " + " | ".join(padded[0]) + " |"
    sep = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join([header, sep, *body])
