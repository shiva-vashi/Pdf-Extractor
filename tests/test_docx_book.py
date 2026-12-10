import tempfile
import unittest
from pathlib import Path
from unittest import mock

import docx  # python-docx (requirements-dev.txt): these tests build and reopen real Word files

import docx_book
from core.exceptions import PdfError
from docx_book import FONT, blocks_of, book_font_size, fit_size, split_pages, write_docx

BOOK = (391.0, 607.0)


class SplitTests(unittest.TestCase):
    def test_combined_text_splits_at_its_markers(self) -> None:
        combined = ("--- page 1 ---\nVIVEKACŪDĀMANI\n\n--- page 2 (no text) ---\n\n"
                    "--- page 3 ---\nline one\n\nline two\n\n--- page 4 (missing) ---\n")
        self.assertEqual(split_pages(combined), {1: "VIVEKACŪDĀMANI", 2: "", 3: "line one\n\nline two", 4: ""})

    def test_text_before_the_first_marker_and_lookalike_lines_are_not_pages(self) -> None:
        self.assertEqual(split_pages("preface\n--- page 2 ---\n--- page two ---\n"), {2: "--- page two ---"})

    def test_blank_lines_separate_paragraphs(self) -> None:
        self.assertEqual(blocks_of("a\nb\n\n \nc"), ["a\nb", "c"])
        self.assertEqual(blocks_of("  "), [""])


class FitTests(unittest.TestCase):
    def test_a_short_page_keeps_the_book_size(self) -> None:
        self.assertEqual(fit_size(["short page"], BOOK, 10.0), 10.0)

    def test_an_overfull_page_is_set_smaller_but_never_below_the_minimum(self) -> None:
        page = ["x" * 60 + "\n" + "y" * 60] * 25
        self.assertLess(fit_size(page, BOOK, 10.0), 10.0)
        self.assertEqual(fit_size(["z" * 60] * 500, BOOK, 10.0), docx_book.MIN_FONT_SIZE_PT)

    def test_devanagari_lines_take_more_room(self) -> None:
        latin, deva = ["a" * 40] * 30, ["अ" * 40] * 30
        self.assertGreater(docx_book.text_height(deva, 10, 300), docx_book.text_height(latin, 10, 300))

    def test_book_size_is_the_largest_that_nearly_every_page_fits(self) -> None:
        normal = (["word " * 12] * 18, BOOK)
        crowded = (["word " * 12] * 40, BOOK)
        self.assertEqual(book_font_size([normal] * 99 + [crowded]), 10.0)  # one outlier in 100 is allowed
        self.assertLess(book_font_size([normal] * 90 + [crowded] * 10), 10.0)
        self.assertEqual(book_font_size([(["word " * 12] * 400, BOOK)]), docx_book.FONT_SIZES_PT[-1])


class WriteDocxTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name) / "gita"
        self.folder.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self, combined: str, sizes: dict[int, tuple[float, float]] | None = None) -> docx_book.DocxResult:
        (self.folder / "combined.txt").write_text(combined, encoding="utf-8")
        return write_docx(self.folder, "gita", sizes if sizes is not None else {1: BOOK, 2: BOOK, 3: BOOK})

    def test_each_book_page_starts_a_word_page_with_its_text_editable(self) -> None:
        result = self.build("--- page 1 ---\nVIVEKACŪDĀMANI\nविवेकचूडामणि\n\n--- page 2 (no text) ---\n\n"
                            "--- page 3 ---\nIntroduction\n\nThe study of any science\n")
        self.assertEqual((result.path, result.pages, result.text_pages), (self.folder / "gita.docx", 3, 2))
        self.assertEqual((result.font_size, result.shrunk_pages), (10.0, []))
        document = docx.Document(str(result.path))
        section = document.sections[0]
        self.assertEqual((round(section.page_width.pt), round(section.page_height.pt)), (391, 607))
        self.assertEqual(round(section.left_margin.pt), docx_book.MARGIN_PT)
        self.assertEqual([p.text for p in document.paragraphs],
                         ["VIVEKACŪDĀMANI\nविवेकचूडामणि", "", "Introduction", "The study of any science"])
        self.assertEqual([p.paragraph_format.page_break_before for p in document.paragraphs],
                         [None, True, True, None])  # no blank first page, and paragraphs within a page don't break
        normal = document.styles["Normal"]
        self.assertEqual((normal.font.name, normal.font.size.pt), (FONT, 10.0))
        fonts = normal.element.rPr.rFonts
        self.assertEqual(fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}cs"),
                         docx_book.DEVANAGARI_FONT)
        devanagari, latin = document.paragraphs[0].paragraph_format, document.paragraphs[2].paragraph_format
        self.assertGreater(devanagari.line_spacing, latin.line_spacing)

    def test_an_overfull_page_is_set_smaller_on_its_own(self) -> None:
        crowded = "\n\n".join(["a crowded line of text " * 3] * 60)
        short = "".join(f"--- page {n} ---\nshort\n\n" for n in range(1, 61))
        result = self.build(f"{short}--- page 61 ---\n{crowded}\n", {})  # one outlier in 61 pages
        self.assertEqual((result.font_size, result.shrunk_pages), (10.0, [61]))
        document = docx.Document(str(result.path))
        self.assertIsNone(document.paragraphs[0].runs[0].font.size)  # the book size comes from the style
        self.assertLess(document.paragraphs[60].runs[0].font.size.pt, 10.0)

    def test_a_short_book_with_a_crowded_page_is_set_smaller_throughout(self) -> None:
        crowded = "\n\n".join(["a crowded line of text " * 3] * 30)
        result = self.build(f"--- page 1 ---\nshort\n\n--- page 2 ---\n{crowded}\n")
        self.assertLess(result.font_size, 10.0)  # no outlier allowed in 2 pages: the whole book gets smaller

    def test_a_page_of_another_size_starts_a_new_section(self) -> None:
        result = self.build("--- page 1 ---\na\n\n--- page 2 ---\nb\n\n--- page 3 ---\nc\n",
                            {1: BOOK, 2: BOOK, 3: (600.0, 400.0)})
        document = docx.Document(str(result.path))
        self.assertEqual([(round(s.page_width.pt), round(s.page_height.pt)) for s in document.sections],
                         [(391, 607), (600, 400)])
        self.assertIsNone(document.paragraphs[2].paragraph_format.page_break_before)  # the section breaks

    def test_unknown_page_sizes_use_the_default(self) -> None:
        document = docx.Document(str(self.build("--- page 1 ---\na\n", {}).path))
        self.assertEqual(round(document.sections[0].page_width.pt), round(docx_book.DEFAULT_PAGE_PT[0]))

    def test_missing_or_markerless_combined_text_is_an_error(self) -> None:
        with self.assertRaisesRegex(PdfError, "doesn't exist"):
            write_docx(self.folder, "gita", {})
        with self.assertRaisesRegex(PdfError, "no '--- page N ---' markers"):
            self.build("just text")

    def test_a_locked_word_file_asks_to_close_it_and_leaves_no_temp_file(self) -> None:
        (self.folder / "combined.txt").write_text("--- page 1 ---\na\n", encoding="utf-8")
        with mock.patch.object(Path, "replace", side_effect=PermissionError("in use")), \
                self.assertRaisesRegex(PdfError, "close it in Word"):
            write_docx(self.folder, "gita", {})
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["combined.txt"])

    def test_other_failures_become_pdf_errors_and_leave_no_temp_file(self) -> None:
        (self.folder / "combined.txt").write_text("--- page 1 ---\na\n", encoding="utf-8")
        with mock.patch.object(Path, "replace", side_effect=OSError("disk full")), \
                self.assertRaisesRegex(PdfError, "couldn't write the Word file for gita: OSError: disk full"):
            write_docx(self.folder, "gita", {})
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["combined.txt"])

    def test_page_sizes_come_from_the_pdf_or_are_empty(self) -> None:
        self.assertEqual(docx_book.pdf_page_sizes(Path(self._tmp.name) / "missing.pdf"), {})


if __name__ == "__main__":
    unittest.main()
