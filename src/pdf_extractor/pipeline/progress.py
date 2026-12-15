"""Progress of one book, logged as `book.progress` every `progress_log_percent` percent of its pages written."""

from __future__ import annotations

import math
import time

from pdf_extractor.core.events import LogContext


class BookProgress:
    """Counts a book's pages as they are written and logs a line each time another `percent` of them is done, and
    when the last one is. The time left is estimated only while OCR runs: pages read from the text layer are written
    almost at once, so before OCR their rate says nothing about the time left. `percent` 0 logs nothing."""

    def __init__(self, ctx: LogContext, book: str, pages: int, percent: float) -> None:
        self._ctx = ctx
        self._book = book
        self._pages = pages
        self._percent = percent
        self._done = 0
        self._next = percent
        self._started = time.perf_counter()
        self._ocr_started: float | None = None
        self._ocr_done = 0

    def ocr_started(self) -> None:
        """Every page written from now on comes from OCR; the time left is estimated from their rate."""
        self._ocr_started = time.perf_counter()

    def ocr_finished(self) -> None:
        """OCR is over (done, or stopped part way): pages still to write are written at once, so no estimate."""
        self._ocr_started = None

    def page_written(self) -> None:
        self._done += 1
        if self._ocr_started is not None:
            self._ocr_done += 1
        if self._percent <= 0 or self._pages <= 0:
            return
        percent = self._done * 100 / self._pages
        if percent < self._next and self._done < self._pages:
            return
        # The next line is due at the next multiple of `percent` above this one, so a jump logs one line, not several.
        self._next = (math.floor(percent / self._percent) + 1) * self._percent
        self._log(percent)

    def _log(self, percent: float) -> None:
        now = time.perf_counter()
        elapsed = now - self._started
        fields: dict[str, float | int] = {"done": self._done, "pages": self._pages, "percent": round(percent, 1),
                                          "elapsed_seconds": round(elapsed, 1)}
        text = f"{self._book}: {self._done} of {self._pages} pages ({percent:.0f}%), {elapsed:.0f}s"
        if self._ocr_started is not None and self._ocr_done and self._done < self._pages:
            left = (now - self._ocr_started) / self._ocr_done * (self._pages - self._done)
            fields["eta_seconds"] = round(left, 1)
            text += f", about {left:.0f}s left"
        self._ctx.info("book.progress", text, "", **fields)
