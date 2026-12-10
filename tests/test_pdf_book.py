import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pdf_extractor.publishing import pdf_book  # fpdf2 and uharfbuzz (requirements-dev.txt): these tests draw real PDFs
from pdf_extractor.publishing.book_structure import ENTRY, Para
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.publishing.pdf_book import write_pdf

BOOK = (391.0, 607.0)
FONTS = pdf_book.fonts_folder(None)
HAS_FONTS = all((FONTS / name).is_file() for name in [*pdf_book.PALATINO.values(), "Nirmala.ttc"])
CONTENTS_BOOK = ("--- page 1 ---\nContents\n\nIntroduction 1\n1. Glory of Spiritual Life 3\n2. The Fit Student 9\n"
                 "3. Negation of the Kośas\n\n--- page 2 ---\n1. Glory of Spiritual\nLife\n(2-3)\n\n"
                 "सत्त्वं विशुद्धं जलवत्तथापि ताभ्यां\n\n"
                 "When this state is veiled by tamas and disturbed by\nrajas, the mind starts seeing things other\n"
                 "than Reality.\n\n3\n\n--- page 3 ---\nGlory of Spiritual Life\n\n3. Negation of the Kośas\n\n"
                 "some text\n\n4\n")


class FontTests(unittest.TestCase):
    def test_the_fonts_come_from_the_configured_folder_or_windows(self) -> None:
        self.assertEqual(pdf_book.fonts_folder(Path("D:/fonts")), Path("D:/fonts"))
        with mock.patch.dict("os.environ", {"WINDIR": "E:\\Win"}):
            self.assertEqual(pdf_book.fonts_folder(None), Path("E:\\Win") / "Fonts")

    def test_missing_font_files_are_named_and_no_pdf_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "combined.txt").write_text("--- page 1 ---\na\n", encoding="utf-8")
            with self.assertRaisesRegex(PdfError, r"Nirmala\.ttc, pala\.ttf, palab\.ttf, palai\.ttf not found"):
                write_pdf(folder, "gita", {}, fonts_dir=folder)
            self.assertFalse((folder / "gita.pdf").exists())

    def test_missing_or_markerless_combined_text_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(PdfError, "doesn't exist"):
                write_pdf(Path(tmp), "gita", {})


@unittest.skipUnless(HAS_FONTS, f"Palatino Linotype and Nirmala UI aren't in {FONTS}")
class WritePdfTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name) / "gita"
        self.folder.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self, combined: str, sizes: dict[int, tuple[float, float]] | None = None) -> pdf_book.PdfResult:
        (self.folder / "combined.txt").write_text(combined, encoding="utf-8")
        return write_pdf(self.folder, "gita", sizes if sizes is not None else {1: BOOK, 2: BOOK, 3: BOOK})

    def test_one_pdf_page_per_book_page_with_links_bookmarks_and_both_fonts(self) -> None:
        result = self.build(CONTENTS_BOOK)
        self.assertEqual((result.path, result.pages, result.shrunk_pages), (self.folder / "gita.pdf", 3, []))
        data = result.path.read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(len(re.findall(rb"/Type /Page\b", data)), 3)
        self.assertEqual(data.count(b"/MediaBox [0 0 391 607]"), 3)  # each page at the source PDF's size
        # two entries reach their headings: "1. Glory..." and "3. Negation..." (found on page 3); the others have
        # no heading or no page
        self.assertEqual((result.links, result.bookmarks), (2, 2))
        self.assertIn(b"/Outlines", data)
        self.assertGreaterEqual(len(re.findall(rb"/Subtype /Link", data)), 2)
        self.assertIn(b"PalatinoLinotype", data)
        self.assertIn(b"NirmalaUI", data)  # the Devanagari verse, shaped with Nirmala UI

    def test_a_crowded_page_is_set_smaller_and_a_full_page_is_spread_to_fill(self) -> None:
        crowded = "\n\n".join(["a crowded line of text, long enough to fill a line of the page " * 2] * 40)
        result = self.build(f"--- page 1 ---\nshort\n\n--- page 2 ---\n{crowded}\n", {})
        self.assertEqual(result.shrunk_pages, [2])
        drawer = pdf_book._Drawer(FONTS, "gita")
        from pdf_extractor.publishing.book_style import PagePlan, text_area
        page = PagePlan(1, [Para("x " * 40)] * 20, BOOK, 10.0, 1.0)
        drawer.add_page(page, 10.0)
        width, room = text_area(BOOK)
        self.assertLess(drawer._height(page.paras, 10.0, width), room)
        self.assertGreater(drawer.pdf.get_y(), room * 0.9)  # drawn spread out to fill the page

    def test_line_counts_match_fpdf2s_own_line_breaking(self) -> None:
        drawer = pdf_book._Drawer(FONTS, "gita")
        drawer.pdf.add_page(format=BOOK)
        text = ("Having explained rajoguṇa and tamoguṇa, Sankara now gives an explanation of sattvaguṇa. "
                "Sattva is ever pure like water. ") * 4
        for para in (Para(text), Para("सत्त्वं विशुद्धं जलवत्तथापि ताभ्यां मिलित्वा सरणाय कल्पते " * 3),
                     Para("1. Devoted Dedication " * 6, ENTRY, page_ref="12"), Para("x" * 400)):
            with self.subTest(para.text[:20]):
                drawer._font(para, 10.0)
                width = 300 - (drawer.pdf.get_string_width(" .... 12") if para.page_ref else 0)
                lines = drawer.pdf.multi_cell(width, 10, para.text, dry_run=True, output="LINES")
                self.assertEqual(drawer._measure(para, 10.0, 300), len(lines))

    def test_text_after_a_devanagari_line_is_set_in_palatino_again(self) -> None:
        # fpdf2 2.9.0 left Nirmala UI active after a Devanagari line, so the next Palatino line came out as garbage
        drawer = pdf_book._Drawer(FONTS, "gita")
        drawer.pdf.add_page(format=BOOK)
        page = drawer.pdf.pages[1]
        for text in ("सर्ववेदान्तसिद्धान्तगोचरं तमगोचरम्", "My salutation to Sri Sadguru Govinda"):
            before = bytes(page.contents)
            drawer._paragraph(Para(text), 10.0, 1.0, 300)
        palatino = drawer.pdf.fonts[pdf_book._BODY_FONT].i
        nirmala = drawer.pdf.fonts[pdf_book._DEVANAGARI_FONT].i
        latin_line = bytes(page.contents)[len(before):]
        fonts_set = re.findall(rb"/F(\d+) [\d.]+ Tf", latin_line)
        self.assertTrue(fonts_set, "the Latin line sets its font")
        self.assertEqual(int(fonts_set[-1]), palatino)
        self.assertNotEqual(palatino, nirmala)

    def test_unplaced_links_point_at_the_first_page(self) -> None:
        drawer = pdf_book._Drawer(FONTS, "gita")
        drawer.pdf.add_page(format=BOOK)
        drawer._link("nowhere")
        self.assertEqual(drawer.finish(), (0, 0))

    def test_a_locked_pdf_asks_to_close_it_and_leaves_no_temp_file(self) -> None:
        (self.folder / "combined.txt").write_text("--- page 1 ---\na\n", encoding="utf-8")
        with mock.patch.object(Path, "replace", side_effect=PermissionError("in use")), \
                self.assertRaisesRegex(PdfError, "close it in your PDF viewer"):
            write_pdf(self.folder, "gita", {})
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["combined.txt"])

    def test_other_failures_become_pdf_errors_and_leave_no_temp_file(self) -> None:
        (self.folder / "combined.txt").write_text("--- page 1 ---\na\n", encoding="utf-8")
        with mock.patch.object(Path, "replace", side_effect=OSError("disk full")), \
                self.assertRaisesRegex(PdfError, "couldn't write the PDF for gita: OSError: disk full"):
            write_pdf(self.folder, "gita", {})
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["combined.txt"])


if __name__ == "__main__":
    unittest.main()
