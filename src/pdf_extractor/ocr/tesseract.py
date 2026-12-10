"""Tesseract OCR through tesserocr, whose wheel bundles the Tesseract engine, so nothing is installed outside .venv.

Each page is rendered with PyMuPDF at `dpi` in grayscale and read with the configured languages. The language
files (`<name>.traineddata`) come from `tessdata_dir`. Pages are shared out to `workers` processes, each of which
loads the models once, and results come back page by page as they finish.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.core.types import OcrPage

ENGINE = "tesseract"
# Tesseract's Latin model sometimes reads IAST's dot-below letters as the look-alike cedilla or comma-below letters
# of other languages (ş for ṣ, ņ for ṇ). Sanskrit transliteration never uses those, so they are mapped back.
IAST_FIXES = str.maketrans({
    "ş": "ṣ", "Ş": "Ṣ", "ș": "ṣ", "Ș": "Ṣ", "ņ": "ṇ", "Ņ": "Ṇ", "ţ": "ṭ", "Ţ": "Ṭ", "ț": "ṭ", "Ț": "Ṭ",
    "ḑ": "ḍ", "Ḑ": "Ḍ", "ļ": "ḷ", "Ļ": "Ḷ", "ŗ": "ṛ", "Ŗ": "Ṛ",
})


# One OCR session per worker process: the PDF and the Tesseract models are loaded once, then reused per page.
_session: dict[str, Any] = {}


def _open_session(pdf_path: Path, languages: str, tessdata: str, dpi: int, iast_fixes: bool) -> None:
    """Load the PDF and the models in this process. Used as the process pool's initializer."""
    # One Tesseract thread per process: the parallelism comes from the processes.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    import pymupdf  # imported here so the package imports without the libraries
    import tesserocr

    _session.update(doc=pymupdf.open(pdf_path), api=tesserocr.PyTessBaseAPI(path=tessdata, lang=languages),
                    dpi=dpi, iast_fixes=iast_fixes, gray=pymupdf.csGRAY)


def _close_session() -> None:
    if "api" in _session:
        _session["api"].End()
        _session["doc"].close()
    _session.clear()


def _ocr_page(page_no: int) -> tuple[int, OcrPage]:
    """OCR one 1-based page with this process's session. Module-level so a worker process can run it."""
    from PIL import Image

    pix = _session["doc"][page_no - 1].get_pixmap(dpi=_session["dpi"], colorspace=_session["gray"])
    api = _session["api"]
    api.SetImage(Image.frombytes("L", (pix.width, pix.height), pix.samples))
    text = api.GetUTF8Text() or ""
    if _session["iast_fixes"]:
        text = text.translate(IAST_FIXES)
    return page_no, OcrPage(text=text, confidence=max(0.0, float(api.MeanTextConf())) / 100)


class TesseractOcr:
    name = ENGINE

    def __init__(self, languages: str, tessdata_dir: Path | None, dpi: int, iast_fixes: bool, workers: int) -> None:
        self.languages = languages
        self.tessdata_dir = tessdata_dir
        self.dpi = dpi
        self.iast_fixes = iast_fixes
        self.workers = max(1, workers)

    def _tessdata(self) -> str:
        folder = self.tessdata_dir or (Path(os.environ["TESSDATA_PREFIX"]) if os.environ.get("TESSDATA_PREFIX")
                                       else None)
        if folder is None:
            raise PdfError("OCR needs language files: set ocr.tessdata_dir in config.local.json or TESSDATA_PREFIX")
        missing = [lang for lang in self.languages.split("+") if not (folder / f"{lang}.traineddata").is_file()]
        if missing:
            raise PdfError(f"OCR language files missing in {folder}: {', '.join(m + '.traineddata' for m in missing)}")
        return str(folder)

    def ocr_pages(self, pdf_path: Path, pages: list[int]) -> Iterator[tuple[int, OcrPage]]:
        """(page, OCR result) for each of `pages` (1-based), yielded as each page finishes, so the caller can write
        it at once. Pages are spread over `workers` processes. Raises PdfError when OCR can't run."""
        if not pages:
            return
        session = (pdf_path, self.languages, self._tessdata(), self.dpi, self.iast_fixes)
        try:
            if self.workers == 1 or len(pages) == 1:
                _open_session(*session)
                try:
                    for page_no in pages:
                        yield _ocr_page(page_no)
                finally:
                    _close_session()
                return
            with ProcessPoolExecutor(max_workers=min(self.workers, len(pages)), initializer=_open_session,
                                     initargs=session) as pool:
                futures = [pool.submit(_ocr_page, page_no) for page_no in pages]
                try:
                    for future in as_completed(futures):
                        yield future.result()
                finally:
                    for future in futures:
                        future.cancel()
        except PdfError:
            raise
        except Exception as exc:
            raise PdfError(f"OCR failed on {pdf_path.name}: {type(exc).__name__}: {exc}") from exc
