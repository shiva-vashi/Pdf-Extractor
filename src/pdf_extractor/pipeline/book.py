"""Runs one PDF book: every extractor reads every page, each page is decided, the pages without a text layer are
OCR'd, and one JSON file is written per page, then the manifest."""

from __future__ import annotations

import time
from pathlib import Path

from pdf_extractor.config import Settings
from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.core.protocols import Extractor, LlmChooser, OcrEngine
from pdf_extractor.core.types import PageResult
from pdf_extractor.pipeline.decision import decide_page, with_ocr
from pdf_extractor.pipeline.extraction import page_texts, run_extractors
from pdf_extractor.pipeline.manifest import build_manifest
from pdf_extractor.pipeline.ocr_runner import run_ocr
from pdf_extractor.pipeline.progress import BookProgress
from pdf_extractor.pipeline.summary import BookSummary
from pdf_extractor.storage.layout import book_id_for, write_manifest, write_page
from pdf_extractor.utilities.text import page_ranges_text


class _PageWriter:
    """Writes decided pages and counts them into the book's summary. A page that can't be written is logged and
    counted as failed; the book carries on."""

    def __init__(self, settings: Settings, summary: BookSummary, ctx: LogContext, progress: BookProgress) -> None:
        self._settings = settings
        self._summary = summary
        self._ctx = ctx
        self._progress = progress

    def __call__(self, page_no: int, result: PageResult) -> None:
        pctx = self._ctx.child(page=page_no)
        summary = self._summary
        try:
            path = write_page(self._settings.output_dir, result)
        except Exception:
            pctx.error("page.fail", f"page {page_no} failed", exc_info=True)
            summary.failed_pages.append(page_no)
            self._progress.page_written()
            return
        if result.method == "ocr" and result.winner is not None:
            summary.ocr_pages += 1
            summary.ocr_confidences.append(result.winner.score)
        elif result.winner is None:
            summary.no_text_pages.append(page_no)
            pctx.debug("page.no_text", "no text on this page", "success", flags=list(result.flags),
                       output=str(path))
        else:
            summary.text_layer_pages += 1
        if result.llm is not None:
            summary.llm_choices += 1 if result.llm.choice else 0
            summary.llm_fallbacks += 0 if result.llm.choice else 1
        pctx.debug("page.write", "page written", "success", output=str(path))
        self._progress.page_written()


def process_book(pdf_path: Path, settings: Settings, extractors: list[Extractor], chooser: LlmChooser | None,
                 ctx: LogContext, book_id: str | None = None, ocr: OcrEngine | None = None) -> BookSummary:
    """Process one PDF. Raises PdfError only when no extractor can read the file at all."""
    book = book_id or book_id_for(pdf_path)
    bctx = ctx.child(book_id=book)
    summary = BookSummary(book_id=book, source_pdf=pdf_path.name, output_dir=settings.output_dir)
    started = time.perf_counter()
    bctx.info("book.start", f"book {pdf_path.name}", source_pdf=str(pdf_path))

    texts, failed = run_extractors(pdf_path, extractors, bctx)
    summary.failed_extractors = failed
    if not texts:
        raise PdfError(f"no extractor could read {pdf_path.name}")

    page_count = max(len(pages) for _, pages in texts.values())
    if any(len(pages) != page_count for _, pages in texts.values()):
        bctx.warning("book.page_count", "extractors disagree on the page count; missing pages count as empty",
                     page_counts={cid: len(pages) for cid, (_, pages) in texts.items()})
    summary.pages = page_count

    # Decide every page from its text layer first, so the pages without one can be OCR'd together in parallel.
    results: dict[int, PageResult] = {}
    for index in range(page_count):
        page_no = index + 1
        pctx = bctx.child(page=page_no)
        try:
            results[page_no] = decide_page(book, pdf_path.name, page_no, page_texts(texts, index), settings,
                                           chooser, pctx)
        except Exception:
            pctx.error("page.fail", f"page {page_no} failed", exc_info=True)
            summary.failed_pages.append(page_no)

    progress = BookProgress(bctx, book, page_count - len(summary.failed_pages), settings.progress_log_percent)
    write = _PageWriter(settings, summary, bctx, progress)
    # Pages that need no OCR are written first; OCR pages are written one by one as OCR finishes them.
    summary.no_text_layer_pages = [p for p, r in results.items() if r.winner is None]
    to_ocr = summary.no_text_layer_pages if ocr is not None else []
    for page_no, result in sorted(results.items()):
        if page_no not in to_ocr:
            write(page_no, result)
    if ocr is not None and to_ocr:
        engine = ocr
        progress.ocr_started()
        done = run_ocr(pdf_path, to_ocr, engine, bctx,
                       lambda page_no, read: write(page_no, with_ocr(results[page_no], read, engine.name, settings)))
        progress.ocr_finished()
        for page_no in to_ocr:
            if page_no not in done:
                write(page_no, results[page_no])  # OCR stopped before this page: it stays deferred

    summary.failed_pages.sort()
    summary.no_text_pages.sort()
    if summary.no_text_pages:
        # One warning per book rather than one per page: a scanned book would otherwise print a line per page.
        why = "blank or unreadable even by OCR" if ocr is not None else "no text layer; OCR is off"
        bctx.warning("book.no_text", f"{len(summary.no_text_pages)} of {page_count} pages have no text ({why})",
                     "success", pages=page_ranges_text(summary.no_text_pages))
    ms = (time.perf_counter() - started) * 1000
    write_manifest(settings.output_dir, book, build_manifest(summary, settings, ctx.run_id))
    bctx.info("book.done", f"book {pdf_path.name} done", "success" if summary.ok else "failure", duration_ms=ms,
              pages=summary.pages, text_layer_pages=summary.text_layer_pages,
              no_text_layer_pages=len(summary.no_text_layer_pages), ocr_pages=summary.ocr_pages,
              no_text_pages=len(summary.no_text_pages), failed_pages=len(summary.failed_pages),
              failed_extractors=failed, llm_choices=summary.llm_choices, llm_fallbacks=summary.llm_fallbacks)
    return summary
