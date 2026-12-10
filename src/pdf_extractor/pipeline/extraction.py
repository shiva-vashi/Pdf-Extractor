"""Every extractor reads the whole PDF; one that fails is logged and the book carries on with the others."""

from __future__ import annotations

import time
from pathlib import Path

from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.core.protocols import Extractor

ExtractedTexts = dict[str, tuple[str, list[str]]]  # extractor ID -> (library, raw text per page)


def run_extractors(pdf_path: Path, extractors: list[Extractor], ctx: LogContext) -> tuple[ExtractedTexts, list[str]]:
    """Returns {id: (library, pages)} for the extractors that worked, and the IDs that failed."""
    results: ExtractedTexts = {}
    failed: list[str] = []
    for ext in extractors:
        started = time.perf_counter()
        try:
            pages = ext.extract_pages(pdf_path)
        except Exception as exc:
            # An expected PdfError is logged without a traceback; anything else is a bug, so it gets one.
            ctx.error("extract.fail", f"{ext.name} couldn't read the PDF", exc_info=not isinstance(exc, PdfError),
                      extractor=ext.name, error=f"{type(exc).__name__}: {exc}")
            failed.append(ext.name)
            continue
        ms = (time.perf_counter() - started) * 1000
        chars = sum(len(p) for p in pages)
        ctx.info("extract.pages", f"{ext.name} read the text layer", "success", duration_ms=ms,
                 extractor=ext.name, pages=len(pages), chars=chars)
        results[ext.name] = (ext.name, pages)
    return results, failed


def page_texts(texts: ExtractedTexts, index: int) -> dict[str, tuple[str, str]]:
    """One page's raw text from each extractor; a page an extractor didn't return counts as empty."""
    return {cid: (lib, pages[index] if index < len(pages) else "") for cid, (lib, pages) in texts.items()}
