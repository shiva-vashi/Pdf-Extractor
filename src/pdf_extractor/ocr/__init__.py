"""OCR for pages without a text layer: the page is rendered as an image and read by an OCR engine."""

from __future__ import annotations

from pdf_extractor.config import OcrSettings
from pdf_extractor.core.events import LogContext
from pdf_extractor.core.protocols import OcrEngine
from pdf_extractor.ocr.tesseract import TesseractOcr


def build_ocr(settings: OcrSettings, workers: int, ctx: LogContext | None = None) -> OcrEngine | None:
    """None when OCR is off. Tesseract is the only engine. `ctx` logs language file downloads."""
    if not settings.enabled:
        return None
    return TesseractOcr(settings.languages, settings.tessdata_dir, settings.dpi, settings.iast_fixes, workers, ctx)
