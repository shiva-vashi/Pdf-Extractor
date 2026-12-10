"""Tesseract OCR through tesserocr, whose wheel bundles the Tesseract engine, so nothing is installed outside .venv.

Each page is rendered with PyMuPDF at `dpi` in grayscale and read with the configured languages. The language
files (`<name>.traineddata`) come from `tessdata_dir`, downloaded there the first time they are needed (see
tessdata.py). Pages are shared out to `workers` processes, each of which loads the models once, and results come
back page by page as they finish.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.core.types import OcrPage
from pdf_extractor.ocr.tessdata import download_missing, missing_models

ENGINE = "tesseract"
# Tesseract's Latin model sometimes reads IAST's dot-below letters as the look-alike cedilla or comma-below letters
# of other languages (ş for ṣ, ņ for ṇ). Sanskrit transliteration never uses those, so they are mapped back.
IAST_FIXES = str.maketrans({
    "ş": "ṣ", "Ş": "Ṣ", "ș": "ṣ", "Ș": "Ṣ", "ņ": "ṇ", "Ņ": "Ṇ", "ţ": "ṭ", "Ţ": "Ṭ", "ț": "ṭ", "Ț": "Ṭ",
    "ḑ": "ḍ", "Ḑ": "Ḍ", "ļ": "ḷ", "Ļ": "Ḷ", "ŗ": "ṛ", "Ŗ": "Ṛ",
})
# A list label alone on its line: (a), (iv), (3), a), 3).
_LABEL_LINE = re.compile(r"^\(?(?:[a-z]|[ivx]{1,4}|\d{1,2})\)$")
# One detached label can be the book's own layout; two or more on a page is the column mix-up.
_LABELS_FOR_SINGLE_COLUMN = 2


# One OCR session per worker process: the PDF and the Tesseract models are loaded once, then reused per page.
_session: dict[str, Any] = {}


def _open_session(pdf_path: Path, languages: str, tessdata: str, dpi: int, iast_fixes: bool) -> None:
    """Load the PDF and the models in this process. Used as the process pool's initializer."""
    # One Tesseract thread per process: the parallelism comes from the processes.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    import pymupdf  # imported here so the package imports without the libraries
    import tesserocr

    _session.update(doc=pymupdf.open(pdf_path), api=tesserocr.PyTessBaseAPI(path=tessdata, lang=languages),
                    dpi=dpi, iast_fixes=iast_fixes, gray=pymupdf.csGRAY, psm=tesserocr.PSM)


def _close_session() -> None:
    if "api" in _session:
        _session["api"].End()
        _session["doc"].close()
    _session.clear()


def detached_labels(text: str) -> int:
    """How many lines are only a list label, such as `(a)`, `(3)` or `iv)`."""
    return sum(1 for line in text.splitlines() if _LABEL_LINE.match(line.strip()))


def _read(api: Any, image: Any, psm: int) -> tuple[str, float]:
    api.SetPageSegMode(psm)
    api.SetImage(image)
    return api.GetUTF8Text() or "", max(0.0, float(api.MeanTextConf())) / 100


def _ocr_page(page_no: int) -> tuple[int, OcrPage]:
    """OCR one 1-based page with this process's session. Module-level so a worker process can run it."""
    from PIL import Image

    pix = _session["doc"][page_no - 1].get_pixmap(dpi=_session["dpi"], colorspace=_session["gray"])
    api, psm = _session["api"], _session["psm"]
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    text, confidence = _read(api, image, psm.AUTO)
    # Automatic layout analysis can take the hanging labels of a list ((a), (b), ...) for a column of their own and
    # move them, and the page number, away from their items. Reading the page again as one column keeps them in
    # place; that reading is used only when it detaches fewer labels, as it splits paragraphs less reliably.
    labels = detached_labels(text)
    if labels >= _LABELS_FOR_SINGLE_COLUMN:
        column_text, column_confidence = _read(api, image, psm.SINGLE_COLUMN)
        if detached_labels(column_text) < labels:
            text, confidence = column_text, column_confidence
    if _session["iast_fixes"]:
        text = text.translate(IAST_FIXES)
    return page_no, OcrPage(text=text, confidence=confidence)


class TesseractOcr:
    name = ENGINE

    def __init__(self, languages: str, tessdata_dir: Path | None, dpi: int, iast_fixes: bool, workers: int,
                 ctx: LogContext | None = None) -> None:
        self.languages = languages
        self.tessdata_dir = tessdata_dir
        self.dpi = dpi
        self.iast_fixes = iast_fixes
        self.workers = max(1, workers)
        self.ctx = ctx

    def _tessdata(self) -> str:
        """The language files' folder. Missing files are downloaded into tessdata_dir first (not into a folder
        that only TESSDATA_PREFIX names, which belongs to a Tesseract installed outside the app)."""
        folder = self.tessdata_dir or (Path(os.environ["TESSDATA_PREFIX"]) if os.environ.get("TESSDATA_PREFIX")
                                       else None)
        if folder is None:
            raise PdfError("OCR needs language files: set ocr.tessdata_dir in config.local.json or TESSDATA_PREFIX")
        if self.tessdata_dir is not None:
            download_missing(folder, self.languages, self._log_download)
        missing = missing_models(folder, self.languages)
        if missing:
            raise PdfError(f"OCR language files missing in {folder}: {', '.join(m + '.traineddata' for m in missing)}")
        return str(folder)

    def _log_download(self, language: str, url: str, size: int, ms: float) -> None:
        if self.ctx:
            self.ctx.info("ocr.download", f"OCR language file {language}.traineddata downloaded "
                          f"({size / 1_000_000:.0f} MB)", "success", duration_ms=ms, language=language, url=url,
                          bytes=size)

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
