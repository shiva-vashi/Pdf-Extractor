from __future__ import annotations

from pathlib import Path

from core.exceptions import PdfError


class PdfPlumberExtractor:
    """pdfplumber: layout-aware text from the text layer (columns, word boxes). No OCR; slow on large files."""

    name = "pdfplumber"

    def extract_pages(self, pdf_path: Path) -> list[str]:
        import pdfplumber  # imported here so the package imports without the library

        try:
            with pdfplumber.open(pdf_path) as pdf:
                return [page.extract_text() or "" for page in pdf.pages]
        except Exception as exc:
            raise PdfError(f"pdfplumber can't read {pdf_path.name}: {exc}") from exc
