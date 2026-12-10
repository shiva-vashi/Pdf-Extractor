"""What one book's run produced, page by page, for the console line, the log and the manifest."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class BookSummary:
    book_id: str
    source_pdf: str
    pages: int = 0
    text_layer_pages: int = 0
    no_text_layer_pages: list[int] = field(default_factory=list)
    ocr_pages: int = 0
    no_text_pages: list[int] = field(default_factory=list)  # no text even after OCR (blank, or OCR off or failed)
    ocr_confidences: list[float] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    failed_extractors: list[str] = field(default_factory=list)
    llm_choices: int = 0
    llm_fallbacks: int = 0
    output_dir: Path = Path(".")

    @property
    def ok(self) -> bool:
        return not self.failed_pages

    @property
    def folder(self) -> Path:
        return self.output_dir / self.book_id
