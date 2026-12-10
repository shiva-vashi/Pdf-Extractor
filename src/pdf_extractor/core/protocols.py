"""The seams the pipeline depends on: text extractors, the optional OCR engine and the optional LLM chooser."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

from pdf_extractor.core.types import Candidate, OcrPage


class Extractor(Protocol):
    """Reads the embedded text layer of a PDF. One call returns every page, in order."""

    name: str

    def extract_pages(self, pdf_path: Path) -> list[str]:
        """Raw text per page (index 0 is page 1). Raises PdfError when the PDF can't be read."""
        ...


class OcrEngine(Protocol):
    """Reads pages that have no text layer from their image."""

    name: str
    languages: str

    def ocr_pages(self, pdf_path: Path, pages: list[int]) -> Iterator[tuple[int, OcrPage]]:
        """(page, text and confidence) for each 1-based page asked for, in the order they finish. Raises PdfError
        when OCR can't run, possibly after some pages were yielded."""
        ...


class LlmChooser(Protocol):
    """Picks the best candidate by ID. It never writes text."""

    provider: str
    model: str

    def choose(self, candidates: list[Candidate]) -> str:
        """The `id` of the chosen candidate. Raises LlmError on any failure."""
        ...
