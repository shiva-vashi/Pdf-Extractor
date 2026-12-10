"""The text-layer extractors and the registry that builds the ones config.json enables.

Each library is imported inside its extractor's method, so the package imports (and the tests run) without
the libraries installed. A missing library is logged as an extractor failure for the book, not a crash.
"""

from __future__ import annotations

from collections.abc import Callable

from core.exceptions import ConfigError
from core.protocols import Extractor
from extractors.pdfplumber_extractor import PdfPlumberExtractor
from extractors.pymupdf_extractor import PyMuPdfExtractor
from extractors.pypdf_extractor import PyPdfExtractor

_BUILDERS: dict[str, Callable[[], Extractor]] = {
    "pymupdf": PyMuPdfExtractor,
    "pdfplumber": PdfPlumberExtractor,
    "pypdf": PyPdfExtractor,
}


def build_extractors(names: tuple[str, ...] | list[str]) -> list[Extractor]:
    """One extractor per name, in the order given (that order is the score tie-break)."""
    out: list[Extractor] = []
    for name in names:
        builder = _BUILDERS.get(name)
        if builder is None:
            raise ConfigError(f"unknown extractor: {name}")
        out.append(builder())
    return out
