from __future__ import annotations

from pathlib import Path

from pdf_extractor.core.exceptions import PdfError


class PyPdfExtractor:
    """pypdf: a third, independent text-layer reader. Its errors are unlikely to match the other two."""

    name = "pypdf"

    def extract_pages(self, pdf_path: Path) -> list[str]:
        from pypdf import PdfReader  # imported here so the package imports without the library

        try:
            reader = PdfReader(str(pdf_path))
            return [page.extract_text() or "" for page in reader.pages]
        except Exception as exc:
            raise PdfError(f"pypdf can't read {pdf_path.name}: {exc}") from exc
