"""The text-layer extractors and the registry that builds the ones config.json enables.

Each library is imported inside its extractor's method, so the package imports (and the tests run) without
the libraries installed. A missing library is logged as an extractor failure for the book, not a crash.
"""

from __future__ import annotations

from collections.abc import Callable

from pdf_extractor.core.exceptions import ConfigError
from pdf_extractor.core.protocols import Extractor
from pdf_extractor.extractors.pdfplumber_extractor import PdfPlumberExtractor
from pdf_extractor.extractors.pymupdf_extractor import PyMuPdfExtractor
from pdf_extractor.extractors.pypdf_extractor import PyPdfExtractor

_BUILDERS: dict[str, Callable[[int], Extractor]] = {
    "pymupdf": lambda workers: PyMuPdfExtractor(),
    "pdfplumber": PdfPlumberExtractor,
    "pypdf": lambda workers: PyPdfExtractor(),
}


def build_extractors(names: tuple[str, ...] | list[str], workers: int = 1) -> list[Extractor]:
    """One extractor per name, in the order given (that order is the score tie-break). `workers` is how many
    processes an extractor may use for one book; only pdfplumber, the slow one, uses more than one."""
    out: list[Extractor] = []
    for name in names:
        builder = _BUILDERS.get(name)
        if builder is None:
            raise ConfigError(f"unknown extractor: {name}")
        out.append(builder(workers))
    return out
