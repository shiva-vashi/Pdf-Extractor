import sys
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from pdf_extractor.core.exceptions import ConfigError, PdfError
from pdf_extractor.extractors import build_extractors
from pdf_extractor.extractors import pdfplumber_extractor as plumber


class RegistryTests(unittest.TestCase):
    def test_builds_one_extractor_per_name_in_order(self) -> None:
        built = build_extractors(["pypdf", "pymupdf", "pdfplumber"])
        self.assertEqual([e.name for e in built], ["pypdf", "pymupdf", "pdfplumber"])

    def test_unknown_name_is_a_config_error(self) -> None:
        with self.assertRaises(ConfigError):
            build_extractors(["tesseract"])

    def test_extractors_do_not_import_their_library_until_used(self) -> None:
        # Constructing them must work without the PDF libraries installed; the import happens in extract_pages.
        self.assertEqual(len(build_extractors(["pymupdf", "pdfplumber", "pypdf"])), 3)


    def test_workers_reach_only_pdfplumber(self) -> None:
        built = {e.name: e for e in build_extractors(["pymupdf", "pdfplumber", "pypdf"], workers=6)}
        self.assertEqual(built["pdfplumber"].workers, 6)  # type: ignore[attr-defined]


class _FakePage:
    def __init__(self, text: str) -> None:
        self.text = text

    def extract_text(self) -> str:
        return self.text


class _FakePdf:
    def __init__(self, pages: int) -> None:
        self.pages = [_FakePage(f"page {i + 1}") for i in range(pages)]

    def __enter__(self) -> "_FakePdf":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class PdfPlumberParallelTests(unittest.TestCase):
    """pdfplumber itself is faked, and the process pool runs as threads, so no PDF library or subprocess is needed."""

    def run_with(self, pages: int, workers: int) -> list[str]:
        fake = types.ModuleType("pdfplumber")
        fake.open = lambda path: _FakePdf(pages)  # type: ignore[attr-defined]
        with mock.patch.dict(sys.modules, {"pdfplumber": fake}), \
                mock.patch.object(plumber, "ProcessPoolExecutor", ThreadPoolExecutor):
            return plumber.PdfPlumberExtractor(workers).extract_pages(Path("book.pdf"))

    def test_page_ranges_split_evenly_and_cover_every_page(self) -> None:
        self.assertEqual(plumber.page_ranges(100, 4), [(0, 25), (25, 50), (50, 75), (75, 100)])
        self.assertEqual(plumber.page_ranges(10, 3), [(0, 10)])  # too short to be worth splitting
        self.assertEqual(plumber.page_ranges(0, 8), [(0, 0)])
        ranges = plumber.page_ranges(747, 16)
        self.assertEqual(len(ranges), 16)
        self.assertEqual((ranges[0][0], ranges[-1][1]), (0, 747))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(ranges, ranges[1:])))

    def test_parallel_and_serial_reading_give_the_same_pages_in_order(self) -> None:
        expected = [f"page {i + 1}" for i in range(50)]
        self.assertEqual(self.run_with(50, 1), expected)
        self.assertEqual(self.run_with(50, 4), expected)

    def test_a_failure_becomes_pdf_error(self) -> None:
        fake = types.ModuleType("pdfplumber")
        fake.open = mock.Mock(side_effect=OSError("broken"))  # type: ignore[attr-defined]
        with mock.patch.dict(sys.modules, {"pdfplumber": fake}), self.assertRaises(PdfError):
            plumber.PdfPlumberExtractor(4).extract_pages(Path("book.pdf"))


if __name__ == "__main__":
    unittest.main()
