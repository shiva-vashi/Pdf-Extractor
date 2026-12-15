import logging
import unittest
from typing import Any
from unittest import mock

from pdf_extractor.pipeline import progress as progress_module
from pdf_extractor.pipeline.progress import BookProgress
from support import context


class FakeClock:
    """Stands in for time.perf_counter, so durations and estimates are exact."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class BookProgressTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        patcher = mock.patch.object(progress_module.time, "perf_counter", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_pages(self, tracker: BookProgress, count: int, seconds_each: float = 0.0) -> list[dict[str, Any]]:
        """Writes `count` pages and returns the book.progress events logged, as their metadata."""
        with self.assertLogs("pdf_extractor", level="INFO") as logs:
            logging.getLogger("pdf_extractor").info("start")  # so assertLogs never fails on a quiet stretch
            for _ in range(count):
                self.clock.now += seconds_each
                tracker.page_written()
        return [r.event["metadata"] for r in logs.records
                if getattr(r, "event", {}).get("action") == "book.progress"]

    def test_logs_every_percent_of_the_pages(self) -> None:
        tracker = BookProgress(context(), "book", pages=10, percent=20)

        events = self.write_pages(tracker, 10)

        self.assertEqual([e["done"] for e in events], [2, 4, 6, 8, 10])
        self.assertEqual([e["percent"] for e in events], [20.0, 40.0, 60.0, 80.0, 100.0])

    def test_small_books_log_once_per_page_without_repeating_a_step(self) -> None:
        tracker = BookProgress(context(), "book", pages=3, percent=10)

        events = self.write_pages(tracker, 3)

        self.assertEqual([e["done"] for e in events], [1, 2, 3])

    def test_last_page_is_always_logged(self) -> None:
        tracker = BookProgress(context(), "book", pages=7, percent=50)

        events = self.write_pages(tracker, 7)

        self.assertEqual([e["done"] for e in events], [4, 7])

    def test_zero_percent_logs_nothing(self) -> None:
        tracker = BookProgress(context(), "book", pages=5, percent=0)

        self.assertEqual(self.write_pages(tracker, 5), [])

    def test_a_book_without_pages_logs_nothing(self) -> None:
        tracker = BookProgress(context(), "book", pages=0, percent=10)

        self.assertEqual(self.write_pages(tracker, 1), [])

    def test_time_left_is_estimated_only_while_ocr_runs(self) -> None:
        tracker = BookProgress(context(), "book", pages=4, percent=25)
        before_ocr = self.write_pages(tracker, 2)
        tracker.ocr_started()

        during_ocr = self.write_pages(tracker, 2, seconds_each=3.0)

        self.assertTrue(all("eta_seconds" not in e for e in before_ocr))
        self.assertEqual(during_ocr[0]["eta_seconds"], 3.0)  # 1 OCR page in 3 s, 1 page left
        self.assertNotIn("eta_seconds", during_ocr[1])  # the book is done
        self.assertEqual(during_ocr[1]["elapsed_seconds"], 6.0)

    def test_no_estimate_once_ocr_is_over(self) -> None:
        tracker = BookProgress(context(), "book", pages=4, percent=25)
        tracker.ocr_started()
        self.write_pages(tracker, 1, seconds_each=2.0)
        tracker.ocr_finished()

        after_ocr = self.write_pages(tracker, 2)

        self.assertTrue(all("eta_seconds" not in e for e in after_ocr))

    def test_message_names_the_book_and_counts(self) -> None:
        tracker = BookProgress(context(), "Gita", pages=2, percent=50)
        tracker.ocr_started()

        with self.assertLogs("pdf_extractor", level="INFO") as logs:
            self.clock.now += 10
            tracker.page_written()

        self.assertEqual(logs.records[0].getMessage(), "Gita: 1 of 2 pages (50%), 10s, about 10s left")


if __name__ == "__main__":
    unittest.main()
