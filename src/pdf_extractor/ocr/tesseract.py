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
# A line that starts with a list label: "(a) Since ...", "3. Neither ...".
_LABEL_START = re.compile(r"^\(?(?:\d{1,2}|[a-z]|[ivx]{1,4})[.)](?:\s+\S|[A-Z])")
# One detached label can be the book's own layout; two or more on a page is the column mix-up.
_LABELS_FOR_SINGLE_COLUMN = 2
# Signs in Tesseract's layout of a list with hanging labels, as shares of the page's width and height (on a book
# page scanned at 300 dpi a text line is about 45 pixels high and a hanging indent about 60 pixels):
INDENT = 0.025  # a text block this much right of the page's left text edge: items whose labels were dropped
BLOCK_LINES = 0.05  # ... at least about three lines high
BLOCK_WIDTH = 0.4  # ... and a column wide
LABEL_WIDTH = 0.05  # a block this narrow at the left text edge: labels set apart in a column of their own
LABEL_EDGE = 0.02
FOOT = 0.9  # below this share of the height, a narrow block at the left is a verso page number, not a label
# A printed ornament (a divider such as --❖-- between sections) is read as a short line of junk ("~", "KGRS",
# "~ — N -"), and can garble the verse next to it. It is a line centred within ORNAMENT_CENTRE of the width, narrower
# than ORNAMENT_WIDTH, below the running header (ORNAMENT_TOP of the height), with no Devanagari, no digits and at
# most ORNAMENT_LETTERS letters. It is whited out, with a margin of ORNAMENT_MARGIN (width, height), and the page
# read again; one whose margin would touch another line is text, such as quotation marks, and is left alone.
ORNAMENT_CENTRE = 0.06
ORNAMENT_WIDTH = 0.25
ORNAMENT_TOP = 0.08
ORNAMENT_LETTERS = 4
ORNAMENT_MARGIN = (0.012, 0.006)
_DEVANAGARI = re.compile("[\u0900-\u097f]")

Box = tuple[int, int, int, int]


# One OCR session per worker process: the PDF and the Tesseract models are loaded once, then reused per page.
_session: dict[str, Any] = {}


def _open_session(pdf_path: Path, languages: str, tessdata: str, dpi: int, iast_fixes: bool) -> None:
    """Load the PDF and the models in this process. Used as the process pool's initializer."""
    # One Tesseract thread per process: the parallelism comes from the processes.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    import pymupdf  # imported here so the package imports without the libraries
    import tesserocr

    _session.update(doc=pymupdf.open(pdf_path), api=tesserocr.PyTessBaseAPI(path=tessdata, lang=languages),
                    dpi=dpi, iast_fixes=iast_fixes, gray=pymupdf.csGRAY, psm=tesserocr.PSM, blocks=_blocks,
                    lines=_lines)


def _blocks(api: Any) -> list[Box]:
    """The text blocks of the page just read, as (x0, y0, x1, y1) in pixels."""
    import tesserocr

    level = tesserocr.RIL.BLOCK
    boxes = (item.BoundingBox(level) for item in tesserocr.iterate_level(api.GetIterator(), level))
    return [box for box in boxes if box]


def _lines(api: Any) -> list[tuple[Box, str]]:
    """The text lines of the page just read: their box in pixels and their text."""
    import tesserocr

    level = tesserocr.RIL.TEXTLINE
    found = ((item.BoundingBox(level), item.GetUTF8Text(level) or "")
             for item in tesserocr.iterate_level(api.GetIterator(), level))
    return [(box, text.strip()) for box, text in found if box]


def _close_session() -> None:
    if "api" in _session:
        _session["api"].End()
        _session["doc"].close()
    _session.clear()


def detached_labels(text: str) -> int:
    """How many lines are only a list label, such as `(a)`, `(3)` or `iv)`."""
    return sum(1 for line in text.splitlines() if _LABEL_LINE.match(line.strip()))


def labelled_lines(text: str) -> int:
    """How many lines start with a list label, such as `(a) Since` or `3. Neither`."""
    return sum(1 for line in text.splitlines() if _LABEL_START.match(line.strip()))


def looks_like_hanging_list(blocks: list[Box], width: int, height: int) -> bool:
    """True when Tesseract's text blocks (x0, y0, x1, y1) show a list whose hanging labels it may have dropped or
    set apart: an item block indented from the page's text edge, or a narrow block of labels at that edge."""
    if not blocks:
        return False
    edge = min(x0 for x0, _, _, _ in blocks)
    for x0, y0, x1, y1 in blocks:
        if x0 - edge >= INDENT * width and y1 - y0 >= BLOCK_LINES * height and x1 - x0 > BLOCK_WIDTH * width:
            return True
        if x1 - x0 < LABEL_WIDTH * width and x0 - edge < LABEL_EDGE * width and y1 < FOOT * height:
            return True
    return False


def ornament_boxes(lines: list[tuple[Box, str]], width: int, height: int) -> list[Box]:
    """The boxes to white out, margin included, of the lines that are a printed ornament read as text."""
    margin_x, margin_y = int(ORNAMENT_MARGIN[0] * width), int(ORNAMENT_MARGIN[1] * height)
    candidates: list[Box] = []
    others: list[Box] = []
    for (x0, y0, x1, y1), text in lines:
        ornament = (abs((x0 + x1) / 2 - width / 2) < ORNAMENT_CENTRE * width and x1 - x0 < ORNAMENT_WIDTH * width
                    and y0 > ORNAMENT_TOP * height and not _DEVANAGARI.search(text)
                    and not any(ch.isdigit() for ch in text) and sum(ch.isalpha() for ch in text) <= ORNAMENT_LETTERS)
        (candidates if ornament else others).append((x0, y0, x1, y1))
    grown = [(x0 - margin_x, y0 - margin_y, x1 + margin_x, y1 + margin_y) for x0, y0, x1, y1 in candidates]
    return [box for box in grown
            if not any(box[1] < oy1 and oy0 < box[3] and box[0] < ox1 and ox0 < box[2] for ox0, oy0, ox1, oy1 in others)]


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
    ornaments = ornament_boxes(_session["lines"](api), pix.width, pix.height)
    if ornaments:
        from PIL import ImageDraw

        draw = ImageDraw.Draw(image)
        for box in ornaments:
            draw.rectangle(box, fill=255)
        text, confidence = _read(api, image, psm.AUTO)
    # Automatic layout analysis can take the hanging labels of a list ((a), (b), 1., 2., ...) for a column of their
    # own: it moves them, and the page number, away from their items, or drops them. Reading the page again as one
    # column keeps them in place. That reading is used only when it has more items starting with their label or
    # fewer labels left alone on a line, as it splits other pages' paragraphs less reliably.
    detached = detached_labels(text)
    if detached >= _LABELS_FOR_SINGLE_COLUMN or looks_like_hanging_list(_session["blocks"](api), pix.width,
                                                                         pix.height):
        column_text, column_confidence = _read(api, image, psm.SINGLE_COLUMN)
        if labelled_lines(column_text) > labelled_lines(text) or detached_labels(column_text) < detached:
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
