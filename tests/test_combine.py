import json
import tempfile
import unittest
from pathlib import Path

from pdf_extractor.storage.combine import COMBINED_FILE, combine_book, page_files
from pdf_extractor.core.exceptions import PdfError


class CombineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.book = Path(self._tmp.name) / "gita"
        (self.book / "pages").mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def page(self, number: int, text: str | None) -> None:
        winner = None if text is None else {"id": "pymupdf", "text": text, "score": 0.9}
        (self.book / "pages" / f"page-{number:04d}.json").write_text(
            json.dumps({"page": number, "winner": winner}, ensure_ascii=False), encoding="utf-8")

    def manifest(self, pages: int) -> None:
        (self.book / "manifest.json").write_text(json.dumps({"pages": pages}), encoding="utf-8")

    def combined(self) -> str:
        return (self.book / COMBINED_FILE).read_text(encoding="utf-8")

    def test_pages_are_joined_in_order_with_markers_and_exact_text(self) -> None:
        self.page(2, "धर्मक्षेत्रे कुरुक्षेत्रे\n47\n")
        self.page(1, "The Four Qualifications\nviśuddhasattvasya")
        result = combine_book(self.book)
        self.assertEqual(self.combined(),
                         "--- page 1 ---\nThe Four Qualifications\nviśuddhasattvasya\n\n"
                         "--- page 2 ---\nधर्मक्षेत्रे कुरुक्षेत्रे\n47\n")
        self.assertEqual((result.pages, result.text_pages, result.path), (2, 2, self.book / COMBINED_FILE))

    def test_pages_without_text_get_a_no_text_marker(self) -> None:
        self.page(1, None)
        self.page(2, "   ")
        self.page(3, "text")
        result = combine_book(self.book)
        self.assertIn("--- page 1 (no text) ---\n\n--- page 2 (no text) ---\n\n--- page 3 ---\ntext\n", self.combined())
        self.assertEqual(result.no_text_pages, [1, 2])

    def test_pages_in_the_manifest_without_a_file_are_marked_missing(self) -> None:
        self.manifest(4)
        self.page(1, "a")
        self.page(3, "c")
        result = combine_book(self.book)
        self.assertEqual(result.missing_pages, [2, 4])
        self.assertTrue(self.combined().endswith("--- page 4 (missing) ---\n"))

    def test_gaps_are_marked_missing_even_without_a_manifest(self) -> None:
        self.page(1, "a")
        self.page(3, "c")
        self.assertEqual(combine_book(self.book).missing_pages, [2])

    def test_broken_page_files_are_marked_unreadable(self) -> None:
        self.page(1, "a")
        (self.book / "pages" / "page-0002.json").write_text("{not json", encoding="utf-8")
        (self.book / "pages" / "page-0003.json").write_text("[]", encoding="utf-8")
        (self.book / "pages" / "page-0004.json").write_text('{"winner": {"text": 5}}', encoding="utf-8")
        result = combine_book(self.book)
        self.assertEqual(result.unreadable_pages, [2, 3, 4])
        self.assertIn("--- page 2 (unreadable) ---", self.combined())

    def test_a_broken_manifest_falls_back_to_the_page_files(self) -> None:
        (self.book / "manifest.json").write_text("{oops", encoding="utf-8")
        self.page(1, "a")
        self.assertEqual(combine_book(self.book).pages, 1)

    def test_other_files_are_ignored(self) -> None:
        self.page(1, "a")
        (self.book / "pages" / "page-0002.json.tmp").write_text("x", encoding="utf-8")
        (self.book / "notes.json").write_text("{}", encoding="utf-8")
        self.assertEqual(list(page_files(self.book)), [1])

    def test_rebuilding_replaces_the_old_file(self) -> None:
        self.page(1, "old")
        combine_book(self.book)
        self.page(1, "new")
        combine_book(self.book)
        self.assertEqual(self.combined(), "--- page 1 ---\nnew\n")

    def test_a_book_without_page_files_is_an_error(self) -> None:
        with self.assertRaisesRegex(PdfError, "no page files"):
            combine_book(self.book)
        with self.assertRaisesRegex(PdfError, "doesn't exist"):
            combine_book(self.book / "nope")
        (self.book / "pages").rmdir()
        (self.book / "page-0001.json").write_text('{"winner": {"text": "old layout"}}', encoding="utf-8")
        self.assertEqual(page_files(self.book), {})  # only pages/ is read


if __name__ == "__main__":
    unittest.main()
