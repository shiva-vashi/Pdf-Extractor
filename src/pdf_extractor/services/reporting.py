"""What the tasks tell the user after each step. The console implementation is in cli/console.py."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pdf_extractor.pipeline.summary import BookSummary
    from pdf_extractor.publishing.docx_book import DocxResult
    from pdf_extractor.publishing.html_book import HtmlResult
    from pdf_extractor.publishing.pdf_book import PdfResult
    from pdf_extractor.storage.combine import Combined


class Reporter(Protocol):
    def book_extracted(self, summary: BookSummary) -> None: ...

    def combined_written(self, book_id: str, result: Combined) -> None: ...

    def docx_written(self, book_id: str, result: DocxResult) -> None: ...

    def html_written(self, book_id: str, result: HtmlResult) -> None: ...

    def pdf_written(self, book_id: str, result: PdfResult) -> None: ...
