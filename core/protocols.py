"""The two seams the pipeline depends on: text extractors and the optional LLM chooser."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from core.types import Candidate


class Extractor(Protocol):
    """Reads the embedded text layer of a PDF. One call returns every page, in order."""

    name: str

    def extract_pages(self, pdf_path: Path) -> list[str]:
        """Raw text per page (index 0 is page 1). Raises PdfError when the PDF can't be read."""
        ...


class LlmChooser(Protocol):
    """Picks the best candidate by ID. It never writes text."""

    provider: str
    model: str

    def choose(self, candidates: list[Candidate]) -> str:
        """The `id` of the chosen candidate. Raises LlmError on any failure."""
        ...
