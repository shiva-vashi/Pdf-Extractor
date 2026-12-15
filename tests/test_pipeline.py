import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pdf_extractor.core.exceptions import LlmError, PdfError
from pdf_extractor.storage.layout import page_path
from pdf_extractor.pipeline import FLAG_DISAGREE, FLAG_NO_TEXT, FLAG_OCR, FLAG_OCR_EMPTY, process_book
from pdf_extractor.pipeline import book as book_module
from pdf_extractor.storage.layout import book_id_for
from pdf_extractor.utilities.text import page_ranges_text
from pdf_extractor.core.types import OcrPage
from support import FakeChooser, FakeExtractor, FakeOcr, context, long_text, settings_for

CLEAN = long_text()
CORRUPT = CLEAN.replace("soul", "���")


class ProcessBookTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.pdf = self.root / "Gita Bhashya.pdf"
        self.pdf.write_bytes(b"%PDF-fake")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def settings(self, **overrides: object):  # type: ignore[no-untyped-def]
        return settings_for(self.root, **overrides)

    def read_page(self, book: str, page: int) -> dict:  # type: ignore[type-arg]
        with open(page_path(self.root / "out", book, page), encoding="utf-8") as f:
            return json.load(f)

    def test_book_id_is_the_file_stem_with_underscores(self) -> None:
        self.assertEqual(book_id_for(self.pdf), "Gita_Bhashya")

    def test_identical_extractions_pick_the_first_extractor_and_write_one_file_per_page(self) -> None:
        extractors = [FakeExtractor("pymupdf", [CLEAN, CLEAN]), FakeExtractor("pdfplumber", [CLEAN, CLEAN])]
        summary = process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]
        self.assertTrue(summary.ok)
        self.assertEqual(summary.pages, 2)
        self.assertEqual(summary.text_layer_pages, 2)
        page = self.read_page("Gita_Bhashya", 1)
        self.assertEqual(page["winner"]["id"], "pymupdf")
        self.assertEqual(page["method"], "score")
        self.assertFalse(page["conflict"])
        self.assertEqual(page["page"], 1)
        self.assertEqual(len(page["candidates"]), 2)
        manifest = json.loads((self.root / "out" / "Gita_Bhashya" / "manifest.json").read_text("utf-8"))
        self.assertEqual(manifest["pages"], 2)
        self.assertFalse(manifest["llm"]["enabled"])

    def test_corrupted_extraction_loses_on_score_and_is_flagged_as_conflict(self) -> None:
        extractors = [FakeExtractor("pymupdf", [CORRUPT]), FakeExtractor("pdfplumber", [CLEAN])]
        summary = process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]
        self.assertTrue(summary.ok)
        page = self.read_page("Gita_Bhashya", 1)
        self.assertEqual(page["winner"]["id"], "pdfplumber")
        self.assertTrue(page["conflict"])
        self.assertIn(FLAG_DISAGREE, page["flags"])

    def test_page_without_text_layer_is_flagged_and_has_no_winner(self) -> None:
        extractors = [FakeExtractor("pymupdf", ["", long_text()]), FakeExtractor("pdfplumber", ["", long_text()])]
        summary = process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]
        self.assertEqual(summary.no_text_layer_pages, [1])
        page = self.read_page("Gita_Bhashya", 1)
        self.assertIsNone(page["winner"])
        self.assertFalse(page["has_text_layer"])
        self.assertEqual(page["method"], "no_text_layer")
        self.assertIn(FLAG_NO_TEXT, page["flags"])
        self.assertIn("ocr_deferred", page["flags"])

    def test_pages_without_text_layer_give_one_book_warning_not_one_per_page(self) -> None:
        extractors = [FakeExtractor("pymupdf", ["", CLEAN, "", ""]), FakeExtractor("pdfplumber", ["", CLEAN, "", ""])]
        with self.assertLogs("pdf_extractor", level="DEBUG") as logs:
            summary = process_book(self.pdf, self.settings(), extractors, None, context())
        self.assertEqual(summary.no_text_layer_pages, [1, 3, 4])
        warnings = [r.getMessage() for r in logs.records if r.levelname == "WARNING"]
        self.assertEqual(warnings, ["3 of 4 pages have no text (no text layer; OCR is off)"])
        book_warning = next(r for r in logs.records if r.levelname == "WARNING")
        self.assertEqual(book_warning.event["metadata"]["pages"], "1, 3-4")  # type: ignore[attr-defined]

    def scanned(self) -> list[FakeExtractor]:
        return [FakeExtractor("pymupdf", [CLEAN, "", ""]), FakeExtractor("pdfplumber", [CLEAN, "", ""])]

    def test_ocr_text_becomes_the_winner_of_pages_without_a_text_layer(self) -> None:
        ocr = FakeOcr(default=OcrPage(text="  विशुद्धसत्त्वस्य गुणाः प्रसादः\r\nviśuddhasattvasya guṇāḥ  ", confidence=0.93))
        summary = process_book(self.pdf, self.settings(), self.scanned(), None, context(), ocr=ocr)
        self.assertEqual(ocr.asked, [[2, 3]])  # only the pages without a text layer
        self.assertEqual((summary.text_layer_pages, summary.ocr_pages, summary.no_text_pages), (1, 2, []))
        page = self.read_page("Gita_Bhashya", 2)
        self.assertEqual(page["method"], "ocr")
        self.assertFalse(page["has_text_layer"])
        self.assertEqual(page["flags"], [FLAG_NO_TEXT, FLAG_OCR])
        self.assertEqual(page["winner"]["text"], "विशुद्धसत्त्वस्य गुणाः प्रसादः\nviśuddhasattvasya guṇāḥ")  # normalized
        self.assertEqual(page["winner"]["score"], 0.93)
        ocr_cand = page["candidates"][-1]
        self.assertEqual((ocr_cand["id"], ocr_cand["same_as_winner"]), ("tesseract", True))
        self.assertEqual(ocr_cand["components"], {"ocr_confidence": 0.93})
        self.assertEqual(self.read_page("Gita_Bhashya", 1)["method"], "score")
        manifest = json.loads((self.root / "out" / "Gita_Bhashya" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["ocr_pages"], manifest["ocr"]["mean_confidence"]), (2, 0.93))

    def test_ocr_that_finds_too_little_leaves_the_page_without_text(self) -> None:
        ocr = FakeOcr(pages={2: OcrPage(text=long_text(), confidence=0.9), 3: OcrPage(text=" . ", confidence=0.1)})
        with self.assertLogs("pdf_extractor", level="WARNING") as logs:
            summary = process_book(self.pdf, self.settings(), self.scanned(), None, context(), ocr=ocr)
        self.assertEqual((summary.ocr_pages, summary.no_text_pages), (1, [3]))
        page = self.read_page("Gita_Bhashya", 3)
        self.assertIsNone(page["winner"])
        self.assertEqual(page["flags"], [FLAG_NO_TEXT, FLAG_OCR_EMPTY])
        self.assertIn("1 of 3 pages have no text (blank or unreadable even by OCR)", logs.output[-1])

    def test_ocr_failure_is_logged_and_pages_stay_deferred(self) -> None:
        ocr = FakeOcr(error=PdfError("no language files"))
        with self.assertLogs("pdf_extractor", level="ERROR") as logs:
            summary = process_book(self.pdf, self.settings(), self.scanned(), None, context(), ocr=ocr)
        self.assertTrue(summary.ok)
        self.assertEqual(summary.no_text_pages, [2, 3])
        self.assertIn("OCR stopped on Gita Bhashya.pdf after 0 of 2 pages", logs.output[0])
        self.assertEqual(self.read_page("Gita_Bhashya", 2)["flags"], [FLAG_NO_TEXT, "ocr_deferred"])

    def test_pages_read_before_ocr_stops_are_kept(self) -> None:
        ocr = FakeOcr(default=OcrPage(text=long_text(), confidence=0.9), error=PdfError("worker died"), fail_after=1)
        with self.assertLogs("pdf_extractor", level="ERROR"):
            summary = process_book(self.pdf, self.settings(), self.scanned(), None, context(), ocr=ocr)
        self.assertEqual((summary.ocr_pages, summary.no_text_pages), (1, [3]))
        self.assertEqual(self.read_page("Gita_Bhashya", 2)["method"], "ocr")
        self.assertEqual(self.read_page("Gita_Bhashya", 3)["flags"], [FLAG_NO_TEXT, "ocr_deferred"])

    def test_book_progress_is_logged_as_pages_are_written_through_ocr(self) -> None:
        ocr = FakeOcr(default=OcrPage(text=long_text(), confidence=0.9))

        with self.assertLogs("pdf_extractor", level="INFO") as logs:
            process_book(self.pdf, self.settings(progress_log_percent=50), self.scanned(), None, context(), ocr=ocr)

        messages = [r.getMessage() for r in logs.records]
        self.assertTrue(any(m.startswith("OCR of 2 page(s)") for m in messages))
        progress = [m for m in messages if m.startswith("Gita_Bhashya: ")]
        self.assertEqual(len(progress), 2)
        self.assertTrue(progress[0].startswith("Gita_Bhashya: 2 of 3 pages (67%)"))
        self.assertIn("left", progress[0])  # one OCR page done, one to go
        self.assertTrue(progress[1].startswith("Gita_Bhashya: 3 of 3 pages (100%)"))

    def test_book_progress_is_off_at_zero_percent(self) -> None:
        ocr = FakeOcr(default=OcrPage(text=long_text(), confidence=0.9))

        with self.assertLogs("pdf_extractor", level="INFO") as logs:
            process_book(self.pdf, self.settings(progress_log_percent=0), self.scanned(), None, context(), ocr=ocr)

        self.assertFalse(any(getattr(r, "event", {}).get("action") == "book.progress" for r in logs.records))

    def test_pages_with_a_text_layer_never_go_to_ocr(self) -> None:
        ocr = FakeOcr(default=OcrPage(text=long_text(), confidence=0.9))
        extractors = [FakeExtractor("pymupdf", [CLEAN]), FakeExtractor("pdfplumber", [CLEAN])]
        process_book(self.pdf, self.settings(), extractors, None, context(), ocr=ocr)
        self.assertEqual(ocr.asked, [])

    def test_page_ranges_text_compacts_runs(self) -> None:
        self.assertEqual(page_ranges_text([10, 9, 1, 2, 3, 7]), "1-3, 7, 9-10")
        self.assertEqual(page_ranges_text([5]), "5")
        self.assertEqual(page_ranges_text([]), "")

    def test_text_below_min_text_chars_counts_as_no_text_layer(self) -> None:
        extractors = [FakeExtractor("pymupdf", ["Page 1"]), FakeExtractor("pdfplumber", ["Page 1"])]
        summary = process_book(self.pdf, self.settings(min_text_chars=20), extractors, None, context())  # type: ignore[arg-type]
        self.assertEqual(summary.no_text_layer_pages, [1])

    def test_one_failing_extractor_is_logged_and_the_book_continues(self) -> None:
        extractors = [FakeExtractor("pymupdf", error=PdfError("broken")), FakeExtractor("pdfplumber", [CLEAN])]
        summary = process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]
        self.assertTrue(summary.ok)
        self.assertEqual(summary.failed_extractors, ["pymupdf"])
        self.assertEqual(self.read_page("Gita_Bhashya", 1)["winner"]["id"], "pdfplumber")

    def test_unexpected_extractor_bug_is_also_contained(self) -> None:
        extractors = [FakeExtractor("pymupdf", error=ImportError("no module")), FakeExtractor("pdfplumber", [CLEAN])]
        summary = process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]
        self.assertEqual(summary.failed_extractors, ["pymupdf"])

    def test_every_extractor_failing_raises_pdf_error(self) -> None:
        extractors = [FakeExtractor("pymupdf", error=PdfError("x")), FakeExtractor("pdfplumber", error=PdfError("y"))]
        with self.assertRaises(PdfError):
            process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]

    def test_extractors_with_different_page_counts_pad_with_empty_text(self) -> None:
        extractors = [FakeExtractor("pymupdf", [CLEAN, CLEAN]), FakeExtractor("pdfplumber", [CLEAN])]
        summary = process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]
        self.assertEqual(summary.pages, 2)
        page2 = self.read_page("Gita_Bhashya", 2)
        self.assertEqual(page2["winner"]["id"], "pymupdf")

    def test_a_page_that_raises_is_counted_as_failed_and_the_rest_continue(self) -> None:
        extractors = [FakeExtractor("pymupdf", [CLEAN, CLEAN]), FakeExtractor("pdfplumber", [CLEAN, CLEAN])]
        real_write = book_module.write_page
        calls = {"n": 0}

        def flaky(output_dir: Path, result):  # type: ignore[no-untyped-def]
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("disk full")
            return real_write(output_dir, result)

        with mock.patch.object(book_module, "write_page", side_effect=flaky):
            summary = process_book(self.pdf, self.settings(), extractors, None, context())  # type: ignore[arg-type]
        self.assertFalse(summary.ok)
        self.assertEqual(summary.failed_pages, [1])
        self.assertTrue(page_path(self.root / "out", "Gita_Bhashya", 2).exists())


class LlmDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.pdf = self.root / "book.pdf"
        self.pdf.write_bytes(b"%PDF-fake")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def conflicting(self) -> list[FakeExtractor]:
        return [FakeExtractor("pymupdf", [CORRUPT]), FakeExtractor("pdfplumber", [CLEAN])]

    def llm_settings(self, **llm: object):  # type: ignore[no-untyped-def]
        base = {"enabled": True, "provider": "ollama", "host": "http://localhost:11434", "model": "m",
                "timeout_seconds": 5, "only_on_conflict": True}
        base.update(llm)
        return settings_for(self.root, llm=base)

    def page(self) -> dict:  # type: ignore[type-arg]
        with open(page_path(self.root / "out", "book", 1), encoding="utf-8") as f:
            return json.load(f)

    def test_llm_choice_becomes_the_winner_on_conflict(self) -> None:
        chooser = FakeChooser(answer="pymupdf")
        process_book(self.pdf, self.llm_settings(), self.conflicting(), chooser, context(), book_id="book")  # type: ignore[arg-type]
        page = self.page()
        self.assertEqual(page["winner"]["id"], "pymupdf")
        self.assertEqual(page["method"], "llm")
        self.assertEqual(page["llm"]["choice"], "pymupdf")
        self.assertEqual(chooser.asked_with, [["pymupdf", "pdfplumber"]])

    def test_llm_is_not_asked_when_extractors_agree_and_only_on_conflict_is_set(self) -> None:
        chooser = FakeChooser(answer="pdfplumber")
        extractors = [FakeExtractor("pymupdf", [CLEAN]), FakeExtractor("pdfplumber", [CLEAN])]
        process_book(self.pdf, self.llm_settings(), extractors, chooser, context(), book_id="book")  # type: ignore[arg-type]
        self.assertEqual(chooser.asked_with, [])
        self.assertIsNone(self.page()["llm"])

    def test_llm_is_asked_on_every_page_when_only_on_conflict_is_false(self) -> None:
        chooser = FakeChooser(answer="pdfplumber")
        extractors = [FakeExtractor("pymupdf", [CLEAN]), FakeExtractor("pdfplumber", [CLEAN])]
        process_book(self.pdf, self.llm_settings(only_on_conflict=False), extractors, chooser, context(),  # type: ignore[arg-type]
                     book_id="book")
        self.assertEqual(len(chooser.asked_with), 1)
        self.assertEqual(self.page()["method"], "llm")

    def test_unknown_id_falls_back_to_the_top_score(self) -> None:
        chooser = FakeChooser(answer="tesseract")
        summary = process_book(self.pdf, self.llm_settings(), self.conflicting(), chooser, context(),  # type: ignore[arg-type]
                               book_id="book")
        page = self.page()
        self.assertEqual(page["winner"]["id"], "pdfplumber")
        self.assertEqual(page["method"], "score")
        self.assertIn("unknown id", page["llm"]["fallback_reason"])
        self.assertEqual(summary.llm_fallbacks, 1)

    def test_llm_error_falls_back_to_the_top_score(self) -> None:
        chooser = FakeChooser(error=LlmError("ollama at x didn't answer"))
        summary = process_book(self.pdf, self.llm_settings(), self.conflicting(), chooser, context(),  # type: ignore[arg-type]
                               book_id="book")
        page = self.page()
        self.assertEqual(page["method"], "score")
        self.assertIn("didn't answer", page["llm"]["fallback_reason"])
        self.assertEqual(summary.llm_fallbacks, 1)
        self.assertEqual(summary.llm_choices, 0)

    def test_unexpected_llm_crash_also_falls_back(self) -> None:
        chooser = FakeChooser(error=RuntimeError("bug"))
        process_book(self.pdf, self.llm_settings(), self.conflicting(), chooser, context(), book_id="book")  # type: ignore[arg-type]
        self.assertEqual(self.page()["method"], "score")
        self.assertIn("crash", self.page()["llm"]["fallback_reason"])


if __name__ == "__main__":
    unittest.main()
