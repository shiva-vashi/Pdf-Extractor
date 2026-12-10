"""OCR of the pages without a text layer, each page handed on as soon as it is read, with progress logged."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.core.protocols import OcrEngine
from pdf_extractor.core.types import OcrPage

# OCR progress is logged about this often (in pages), and at least every 20 pages.
_PROGRESS_STEPS = 20


def run_ocr(pdf_path: Path, pages: list[int], engine: OcrEngine, ctx: LogContext,
            on_page: Callable[[int, OcrPage], None]) -> set[int]:
    """OCR `pages`, handing each one to `on_page` as soon as it is read, so its file is written at once. Returns
    the pages read. A failure is logged and leaves the rest of the pages deferred; the book carries on."""
    started = time.perf_counter()
    done: set[int] = set()
    every = max(1, min(20, len(pages) // _PROGRESS_STEPS))
    ctx.info("ocr.start", f"OCR of {len(pages)} page(s) without a text layer", engine=engine.name,
             languages=engine.languages, pages=len(pages))
    try:
        for page_no, read in engine.ocr_pages(pdf_path, pages):
            on_page(page_no, read)
            done.add(page_no)
            if len(done) % every == 0 or len(done) == len(pages):
                elapsed = time.perf_counter() - started
                eta = elapsed / len(done) * (len(pages) - len(done))
                ctx.info("ocr.progress", f"OCR {len(done)} of {len(pages)} pages ({elapsed:.0f}s, about {eta:.0f}s left)",
                         done=len(done), pages=len(pages))
    except Exception as exc:
        ctx.error("ocr.fail", f"OCR stopped on {pdf_path.name} after {len(done)} of {len(pages)} pages; "
                  "the rest stay without text", exc_info=not isinstance(exc, PdfError), engine=engine.name,
                  error=f"{type(exc).__name__}: {exc}")
        return done
    ms = (time.perf_counter() - started) * 1000
    ctx.info("ocr.pages", f"OCR read {len(done)} page(s) without a text layer", "success", duration_ms=ms,
             engine=engine.name, languages=engine.languages, pages=len(done))
    return done
