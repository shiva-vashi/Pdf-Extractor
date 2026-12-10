from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from pdf_extractor.core.exceptions import PdfError

# Below this many pages a book is read in one process: starting workers would cost more than it saves.
MIN_PAGES_PER_WORKER = 8


def page_ranges(pages: int, workers: int) -> list[tuple[int, int]]:
    """`pages` split into at most `workers` contiguous [start, stop) ranges of near-equal size, each at least
    MIN_PAGES_PER_WORKER long (except when the whole book is shorter)."""
    count = max(1, min(workers, pages // MIN_PAGES_PER_WORKER))
    size, extra = divmod(pages, count)
    ranges: list[tuple[int, int]] = []
    start = 0
    for i in range(count):
        stop = start + size + (1 if i < extra else 0)
        ranges.append((start, stop))
        start = stop
    return ranges


def _extract_range(pdf_path: Path, start: int, stop: int) -> list[str]:
    """Pages [start, stop) of one PDF. Module-level so a worker process can import and run it."""
    import pdfplumber  # imported here so the package imports without the library

    with pdfplumber.open(pdf_path) as pdf:
        return [page.extract_text() or "" for page in pdf.pages[start:stop]]


class PdfPlumberExtractor:
    """pdfplumber: layout-aware text from the text layer (columns, word boxes). No OCR.

    It is pure Python and by far the slowest of the three (about 35x PyMuPDF), so a long book is split into page
    ranges read by `workers` processes in parallel. workers=1 reads it in this process.
    """

    name = "pdfplumber"

    def __init__(self, workers: int = 1) -> None:
        self.workers = max(1, workers)

    def extract_pages(self, pdf_path: Path) -> list[str]:
        import pdfplumber  # imported here so the package imports without the library

        try:
            with pdfplumber.open(pdf_path) as pdf:
                ranges = page_ranges(len(pdf.pages), self.workers)
                if len(ranges) == 1:
                    return [page.extract_text() or "" for page in pdf.pages]
            with ProcessPoolExecutor(max_workers=len(ranges)) as pool:
                parts = pool.map(_extract_range, [pdf_path] * len(ranges), *zip(*ranges))
                return [text for part in parts for text in part]
        except Exception as exc:
            raise PdfError(f"pdfplumber can't read {pdf_path.name}: {exc}") from exc
