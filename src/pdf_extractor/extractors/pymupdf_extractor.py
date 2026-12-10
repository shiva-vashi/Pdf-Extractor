from __future__ import annotations

from pathlib import Path

from pdf_extractor.core.exceptions import PdfError


class PyMuPdfExtractor:
    """PyMuPDF (`pymupdf`): the embedded text layer. Fast and exact on digital PDFs, empty on scanned pages."""

    name = "pymupdf"

    def extract_pages(self, pdf_path: Path) -> list[str]:
        import pymupdf  # imported here so the package imports without the library

        try:
            with pymupdf.open(pdf_path) as doc:
                return [page.get_text("text") for page in doc]
        except Exception as exc:
            raise PdfError(f"pymupdf can't read {pdf_path.name}: {exc}") from exc
