"""The console: UTF-8 output, and one line per book and per whole-book file written."""

from __future__ import annotations

import sys

from pdf_extractor.pipeline.summary import BookSummary
from pdf_extractor.publishing.docx_book import DocxResult
from pdf_extractor.publishing.html_book import HtmlResult
from pdf_extractor.publishing.pdf_book import PdfResult
from pdf_extractor.storage.combine import Combined


def use_utf8_console() -> None:
    """Write the console as UTF-8. When stdout or stderr is redirected (Task Scheduler, `> file`), Windows
    Python uses the ANSI code page, and printing a Devanagari book name would raise UnicodeEncodeError."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")


class ConsoleReporter:
    """Prints the summary lines documented in docs/reference/cli.md."""

    def book_extracted(self, summary: BookSummary) -> None:
        print(f"{summary.book_id}: {summary.pages} pages, {summary.text_layer_pages} from the text layer, "
              f"{summary.ocr_pages} by OCR, {len(summary.no_text_pages)} without text, "
              f"{len(summary.failed_pages)} failed -> {summary.folder}")

    def combined_written(self, book_id: str, result: Combined) -> None:
        gaps = len(result.no_text_pages) + len(result.missing_pages) + len(result.unreadable_pages)
        print(f"{book_id}: combined text, {result.text_pages} of {result.pages} pages with text"
              f"{f', {gaps} marked without' if gaps else ''} -> {result.path}")

    def docx_written(self, book_id: str, result: DocxResult) -> None:
        smaller = f", {len(result.shrunk_pages)} set smaller to fit" if result.shrunk_pages else ""
        print(f"{book_id}: Word file, {result.pages} pages, {result.text_pages} with text, {result.font_size:g} pt"
              f"{smaller} -> {result.path}")

    def html_written(self, book_id: str, result: HtmlResult) -> None:
        smaller = f", {len(result.shrunk_pages)} set smaller to fit" if result.shrunk_pages else ""
        print(f"{book_id}: HTML, {result.pages} pages, {result.font_size:g} pt{smaller} -> {result.path} "
              "(print it from a browser to make a PDF)")

    def pdf_written(self, book_id: str, result: PdfResult) -> None:
        smaller = f", {len(result.shrunk_pages)} set smaller to fit" if result.shrunk_pages else ""
        print(f"{book_id}: PDF, {result.pages} pages, {result.font_size:g} pt{smaller}, {result.links} contents "
              f"links, {result.bookmarks} bookmarks -> {result.path}")
