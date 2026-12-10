"""The whole-book files written after a book's pages: combined.txt, then the .docx, .html and .pdf built from it.

Each output is one class with the same `write(book)` method, so a task runs a list of them and a new format is a
new class. Each logs its own events, tells the reporter, and returns False (logged) when it couldn't be written.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.publishing.docx_book import DocxResult
from pdf_extractor.publishing.html_book import HtmlResult
from pdf_extractor.publishing.pdf_book import PdfResult
from pdf_extractor.services.reporting import Reporter
from pdf_extractor.storage.combine import COMBINED_FILE, combine_book
from pdf_extractor.utilities.text import page_ranges_text

PageSizes = dict[int, tuple[float, float]]
DocxWriter = Callable[[Path, str, PageSizes], DocxResult]
HtmlWriter = Callable[[Path, str, PageSizes], HtmlResult]
PdfWriter = Callable[[Path, str, PageSizes, Path | None], PdfResult]
PageSizeReader = Callable[[Path], PageSizes]


@dataclass(frozen=True)
class Book:
    pdf: Path
    book_id: str
    folder: Path  # <output_dir>/<book_id>


class BookOutput(Protocol):
    @property
    def required(self) -> bool:
        """True when the outputs after this one are built from it, so they are skipped when it fails."""
        ...

    def write(self, book: Book) -> bool: ...


def write_outputs(book: Book, outputs: Sequence[BookOutput]) -> bool:
    """Write each output in order. False when any failed; a failed required output skips the ones after it."""
    ok = True
    for output in outputs:
        if not output.write(book):
            ok = False
            if output.required:
                break
    return ok


class CombinedTextOutput:
    """<book>/combined.txt from the page files on disk. With `rebuild` off, an existing combined.txt is kept, so
    edits made to it carry into the .docx and .pdf."""

    required = True

    def __init__(self, ctx: LogContext, reporter: Reporter, rebuild: bool = True) -> None:
        self._ctx = ctx
        self._reporter = reporter
        self._rebuild = rebuild

    def write(self, book: Book) -> bool:
        if not self._rebuild and (book.folder / COMBINED_FILE).is_file():
            return True
        bctx = self._ctx.child(book_id=book.book_id)
        try:
            result = combine_book(book.folder)
        except (PdfError, OSError) as exc:
            bctx.error("combine.fail", f"couldn't write the combined text: {exc}",
                       error=f"{type(exc).__name__}: {exc}")
            return False
        bctx.info("combine.done", f"combined text of {result.pages} pages written", "success",
                  output=str(result.path), pages=result.pages, text_pages=result.text_pages,
                  no_text_pages=len(result.no_text_pages), missing_pages=len(result.missing_pages),
                  unreadable_pages=len(result.unreadable_pages))
        if result.missing_pages or result.unreadable_pages:
            bctx.warning("combine.gaps", "pages without a usable page file are marked in the combined text",
                         "fallback", missing=page_ranges_text(result.missing_pages),
                         unreadable=page_ranges_text(result.unreadable_pages))
        self._reporter.combined_written(book.book_id, result)
        return True


class WordFileOutput:
    """<book>/<book>.docx from combined.txt, one Word page per book page at the source PDF's page sizes."""

    required = False

    def __init__(self, ctx: LogContext, reporter: Reporter, write_docx: DocxWriter,
                 page_sizes: PageSizeReader) -> None:
        self._ctx = ctx
        self._reporter = reporter
        self._write_docx = write_docx
        self._page_sizes = page_sizes

    def write(self, book: Book) -> bool:
        bctx = self._ctx.child(book_id=book.book_id)
        started = time.perf_counter()
        try:
            result = self._write_docx(book.folder, book.book_id, self._page_sizes(book.pdf))
        except PdfError as exc:
            bctx.error("docx.fail", str(exc), error=str(exc))
            return False
        bctx.info("docx.done", f"Word file of {result.pages} pages written", "success",
                  duration_ms=(time.perf_counter() - started) * 1000, output=str(result.path), pages=result.pages,
                  text_pages=result.text_pages, size_mb=round(result.path.stat().st_size / 2**20, 1),
                  font_size=result.font_size, smaller_text_pages=page_ranges_text(result.shrunk_pages))
        self._reporter.docx_written(book.book_id, result)
        return True


class HtmlFileOutput:
    """<book>/<book>.html from combined.txt, set like the .docx; a browser prints it to PDF, shaping Devanagari
    itself, so no package is needed."""

    required = False

    def __init__(self, ctx: LogContext, reporter: Reporter, write_html: HtmlWriter,
                 page_sizes: PageSizeReader) -> None:
        self._ctx = ctx
        self._reporter = reporter
        self._write_html = write_html
        self._page_sizes = page_sizes

    def write(self, book: Book) -> bool:
        bctx = self._ctx.child(book_id=book.book_id)
        started = time.perf_counter()
        try:
            result = self._write_html(book.folder, book.book_id, self._page_sizes(book.pdf))
        except PdfError as exc:
            bctx.error("html.fail", str(exc), error=str(exc))
            return False
        bctx.info("html.done", f"HTML of {result.pages} pages written", "success",
                  duration_ms=(time.perf_counter() - started) * 1000, output=str(result.path), pages=result.pages,
                  text_pages=result.text_pages, size_mb=round(result.path.stat().st_size / 2**20, 1),
                  font_size=result.font_size, smaller_text_pages=page_ranges_text(result.shrunk_pages))
        self._reporter.html_written(book.book_id, result)
        return True


class PdfFileOutput:
    """<book>/<book>.pdf from combined.txt, set like the .docx, with contents links and bookmarks."""

    required = False

    def __init__(self, ctx: LogContext, reporter: Reporter, write_pdf: PdfWriter, page_sizes: PageSizeReader,
                 fonts_dir: Path | None) -> None:
        self._ctx = ctx
        self._reporter = reporter
        self._write_pdf = write_pdf
        self._page_sizes = page_sizes
        self._fonts_dir = fonts_dir

    def write(self, book: Book) -> bool:
        bctx = self._ctx.child(book_id=book.book_id)
        started = time.perf_counter()
        try:
            result = self._write_pdf(book.folder, book.book_id, self._page_sizes(book.pdf), self._fonts_dir)
        except PdfError as exc:
            bctx.error("pdf.fail", str(exc), error=str(exc))
            return False
        bctx.info("pdf.done", f"PDF of {result.pages} pages written", "success",
                  duration_ms=(time.perf_counter() - started) * 1000, output=str(result.path), pages=result.pages,
                  size_mb=round(result.path.stat().st_size / 2**20, 1), font_size=result.font_size,
                  smaller_text_pages=page_ranges_text(result.shrunk_pages), links=result.links,
                  bookmarks=result.bookmarks)
        self._reporter.pdf_written(book.book_id, result)
        return True
