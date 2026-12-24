from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)


@dataclass
class OCRResult:
    text: str
    confidence: float | None
    engine: str
    available: bool
    warning: str | None = None


class OCRProvider(Protocol):
    name: str
    is_available: bool

    def extract_text(self, image_path: Path) -> OCRResult: ...


class UnavailableOCRProvider:
    name = "none"
    is_available = False

    def extract_text(self, image_path: Path) -> OCRResult:
        return OCRResult(
            text="",
            confidence=None,
            engine="none",
            available=False,
            warning=(
                "No local OCR engine is installed (install PaddleOCR or Tesseract from "
                "backend/requirements-optional.txt to extract text from scanned pages/images)."
            ),
        )


class RapidOCRAdapter:
    """100% local offline PP-OCR models running natively on ONNX Runtime (CPU)."""

    name = "rapidocr"

    def __init__(self) -> None:
        self._engine = None
        self.is_available = False
        try:
            import rapidocr_onnxruntime  # noqa: F401

            self.is_available = True
        except Exception:
            self.is_available = False

    def _get_engine(self):
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore

            self._engine = RapidOCR()
        return self._engine

    def extract_text(self, image_path: Path) -> OCRResult:
        if not self.is_available:
            return UnavailableOCRProvider().extract_text(image_path)
        try:
            ocr = self._get_engine()
            result, _elapsed = ocr(str(image_path))
            lines: list[str] = []
            scores: list[float] = []
            for item in result or []:
                if item and len(item) >= 3:
                    text_val = item[1]
                    conf = item[2]
                    if text_val and str(text_val).strip():
                        lines.append(str(text_val).strip())
                        try:
                            scores.append(float(conf))
                        except (TypeError, ValueError):
                            pass
            avg_conf = round(sum(scores) / len(scores), 3) if scores else None
            return OCRResult(
                text="\n".join(lines).strip(),
                confidence=avg_conf,
                engine=self.name,
                available=True,
            )
        except Exception as exc:
            logger.warning("RapidOCR failed on %s: %s", image_path.name, exc)
            return OCRResult(
                text="",
                confidence=None,
                engine=self.name,
                available=True,
                warning=f"RapidOCR failed: {exc}",
            )


class PaddleOCRAdapter:
    name = "paddleocr"

    def __init__(self) -> None:
        self._engine = None
        self.is_available = False
        try:
            import paddleocr  # noqa: F401

            self.is_available = True
        except Exception:
            self.is_available = False

    def _get_engine(self):
        if self._engine is None:
            from paddleocr import PaddleOCR  # type: ignore

            self._engine = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
        return self._engine

    def extract_text(self, image_path: Path) -> OCRResult:
        if not self.is_available:
            return UnavailableOCRProvider().extract_text(image_path)
        try:
            ocr = self._get_engine()
            result = ocr.ocr(str(image_path), cls=True)
            lines: list[str] = []
            scores: list[float] = []
            for block in result or []:
                for item in block or []:
                    if item and len(item) >= 2:
                        text_val, conf = item[1]
                        if text_val:
                            lines.append(str(text_val))
                            if isinstance(conf, (int, float)):
                                scores.append(float(conf))
            avg_conf = round(sum(scores) / len(scores), 3) if scores else None
            return OCRResult(
                text="\n".join(lines).strip(),
                confidence=avg_conf,
                engine=self.name,
                available=True,
            )
        except Exception as exc:
            logger.warning("PaddleOCR failed on %s: %s", image_path.name, exc)
            return OCRResult(
                text="",
                confidence=None,
                engine=self.name,
                available=True,
                warning=f"PaddleOCR failed: {exc}",
            )


class TesseractAdapter:
    name = "tesseract"

    def __init__(self) -> None:
        self._has_binary = shutil.which("tesseract") is not None
        try:
            import pytesseract  # noqa: F401

            self.is_available = self._has_binary
        except Exception:
            self.is_available = False

    def extract_text(self, image_path: Path) -> OCRResult:
        if not self.is_available:
            return UnavailableOCRProvider().extract_text(image_path)
        try:
            import pytesseract  # type: ignore
            from PIL import Image

            with Image.open(image_path) as img:
                data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
                words = [w for w in data.get("text", []) if w and w.strip()]
                confs = [
                    float(c)
                    for c, w in zip(data.get("conf", []), data.get("text", []))
                    if w and w.strip() and str(c) not in ("-1", "")
                ]
                avg_conf = round((sum(confs) / len(confs)) / 100.0, 3) if confs else None
                text = pytesseract.image_to_string(img).strip() if words else ""
                return OCRResult(
                    text=text,
                    confidence=avg_conf,
                    engine=self.name,
                    available=True,
                )
        except Exception as exc:
            logger.warning("Tesseract failed on %s: %s", image_path.name, exc)
            return OCRResult(
                text="",
                confidence=None,
                engine=self.name,
                available=True,
                warning=f"Tesseract failed: {exc}",
            )


_cached_ocr: tuple[str, OCRProvider] | None = None


def get_ocr_provider(preference: str = "auto") -> OCRProvider:
    global _cached_ocr
    pref = (preference or "auto").lower()
    if _cached_ocr and _cached_ocr[0] == pref:
        return _cached_ocr[1]

    provider: OCRProvider
    if pref == "none":
        provider = UnavailableOCRProvider()
    elif pref == "rapidocr":
        candidate = RapidOCRAdapter()
        provider = candidate if candidate.is_available else UnavailableOCRProvider()
    elif pref == "paddleocr":
        candidate = PaddleOCRAdapter()
        provider = candidate if candidate.is_available else UnavailableOCRProvider()
    elif pref == "tesseract":
        candidate = TesseractAdapter()
        provider = candidate if candidate.is_available else UnavailableOCRProvider()
    else:
        rapid = RapidOCRAdapter()
        if rapid.is_available:
            provider = rapid
        else:
            paddle = PaddleOCRAdapter()
            if paddle.is_available:
                provider = paddle
            else:
                tess = TesseractAdapter()
                provider = tess if tess.is_available else UnavailableOCRProvider()

    _cached_ocr = (pref, provider)
    return provider


def is_docling_available() -> bool:
    try:
        import docling  # noqa: F401

        return True
    except Exception:
        return False
