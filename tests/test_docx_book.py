import tempfile
import unittest
from pathlib import Path
from unittest import mock

import docx  # python-docx (requirements-dev.txt): these tests build and reopen real Word files

from pdf_extractor.publishing import book_style
from pdf_extractor.publishing import docx_book
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.publishing.docx_book import write_docx

BOOK = (391.0, 607.0)
TOP = book_style.FONT_SIZES_PT[0]  # the largest book size
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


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
        self.assertEqual((result.font_size, result.shrunk_pages), (TOP, []))
        document = docx.Document(str(result.path))
        self.assertEqual(len(document.sections), 3)  # each book page is a section, so it starts a new page
        section = document.sections[0]
        self.assertEqual((round(section.page_width.pt), round(section.page_height.pt)), (391, 607))
        self.assertEqual(round(section.left_margin.pt), book_style.MARGIN_PT)
        self.assertEqual([p.text for p in document.paragraphs],
                         ["VIVEKACŪDĀMANI\nविवेकचूडामणि", "", "Introduction", "The study of any science"])
        self.assertIsNone(document.paragraphs[0].alignment)  # a book without contents: plain, left-aligned text
        self.assertEqual([p.paragraph_format.page_break_before for p in document.paragraphs], [None] * 4)
        normal = document.styles["Normal"]
        self.assertEqual((normal.font.name, normal.font.size.pt), (book_style.FONT, TOP))
        fonts = normal.element.rPr.rFonts
        self.assertEqual(fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}cs"),
                         book_style.DEVANAGARI_FONT)
        devanagari, latin = document.paragraphs[0].paragraph_format, document.paragraphs[2].paragraph_format
        self.assertGreater(devanagari.line_spacing, latin.line_spacing)

    def test_contents_entries_link_to_bold_centred_chapter_headings(self) -> None:
        result = self.build("--- page 1 ---\nContents\n\nIntroduction 1\n1. Glory of Spiritual Life 3\n"
                            "2. The Fit Student 9\n\n--- page 2 ---\n1. Glory of Spiritual\nLife\n(2-3)\n\n"
                            "When this state is veiled by tamas and disturbed by\nrajas, the mind starts seeing things other\n"
                            "than Reality.\n\n3\n"
                            "\n--- page 3 ---\nGlory of Spiritual Life\n\nsome text\n\n4\n",
                            {1: BOOK, 2: BOOK, 3: BOOK})
        document = docx.Document(str(result.path))
        paragraphs = {p.text: p for p in document.paragraphs}
        contents = paragraphs["Contents"]
        self.assertEqual((contents.alignment, contents.runs[0].font.bold), (1, True))  # 1: centred
        entry = paragraphs["1. Glory of Spiritual Life\t3"]
        link = entry._p.find(f"{W}hyperlink")
        self.assertIsNotNone(link)
        heading = paragraphs["1. Glory of Spiritual\nLife"]  # a heading set over two lines stays one heading
        bookmark = heading._p.find(f"{W}bookmarkStart")
        self.assertEqual(link.get(f"{W}anchor"), bookmark.get(f"{W}name"))
        self.assertEqual((heading.style.name, heading.alignment, heading.runs[0].font.bold), ("Heading 1", 1, True))
        self.assertGreater(heading.runs[0].font.size.pt, result.font_size)
        self.assertEqual(paragraphs["(2-3)"].alignment, 1)  # the verse range under the heading
        stop = entry.paragraph_format.tab_stops[0]
        self.assertEqual((stop.alignment, stop.leader), (2, 1))  # right-aligned page number after dots
        prose = paragraphs["When this state is veiled by tamas and disturbed by rajas, the mind starts seeing things "
                           "other than Reality."]
        self.assertEqual(prose.alignment, 3)  # justified
        self.assertNotIn("3", paragraphs)  # page numbers and running headers are in the footer and header
        self.assertNotIn("Glory of Spiritual Life", paragraphs)
        page2, page3 = document.sections[1], document.sections[2]
        self.assertEqual([p.text for p in page2.footer.paragraphs], ["3"])
        self.assertEqual([p.text for p in page2.header.paragraphs], [""])  # a chapter's first page: no header
        header = page3.header.paragraphs[0]
        self.assertEqual((header.text, header.alignment, header.runs[0].font.italic), ("Glory of Spiritual Life", 1, True))
        footer = page3.footer.paragraphs[0]
        self.assertEqual((footer.text, footer.alignment, footer.runs[0].font.italic), ("4", 1, None))
        self.assertFalse(page3.header.is_linked_to_previous)
        self.assertIsNone(entry._p.find(f"{W}bookmarkStart"))
        # "Introduction" and "The Fit Student" have no heading: links to the top of their pages, or none at all
        intro = paragraphs["Introduction\t1"]
        self.assertIsNone(intro._p.find(f"{W}hyperlink"))  # page 1 is the contents page itself
        self.assertIsNone(paragraphs["2. The Fit Student\t9"]._p.find(f"{W}hyperlink"))  # page 10 doesn't exist

    def test_list_items_hang_their_label(self) -> None:
        result = self.build("--- page 1 ---\n(a) Since it has conditionings (sopadhikatvat) - It is limited,\n"
                            "conditioned, it is not constant. At certain moments\nthis experience is available.\n",
                            {1: BOOK})
        item = docx.Document(str(result.path)).paragraphs[0]
        fmt = item.paragraph_format
        self.assertEqual(item.text, "(a)\tSince it has conditionings (sopadhikatvat) - It is limited, conditioned, it "
                                    "is not constant. At certain moments this experience is available.")
        self.assertEqual((fmt.left_indent, fmt.first_line_indent), (fmt.tab_stops[0].position, -fmt.left_indent))
        self.assertGreater(fmt.left_indent, 0)

    def test_an_overfull_page_is_set_smaller_on_its_own(self) -> None:
        crowded = "\n\n".join(["a crowded line of text " * 3] * 60)
        short = "".join(f"--- page {n} ---\nshort\n\n" for n in range(1, 61))
        result = self.build(f"{short}--- page 61 ---\n{crowded}\n", {})  # one outlier in 61 pages
        self.assertEqual((result.font_size, result.shrunk_pages), (TOP, [61]))
        document = docx.Document(str(result.path))
        self.assertIsNone(document.paragraphs[0].runs[0].font.size)  # the book size comes from the style
        self.assertLess(document.paragraphs[60].runs[0].font.size.pt, TOP)

    def test_a_short_book_with_a_crowded_page_is_set_smaller_throughout(self) -> None:
        crowded = "\n\n".join(["a crowded line of text " * 3] * 30)
        result = self.build(f"--- page 1 ---\nshort\n\n--- page 2 ---\n{crowded}\n")
        self.assertLess(result.font_size, TOP)  # no outlier allowed in 2 pages: the whole book gets smaller

    def test_a_page_of_another_size_gets_its_own_size(self) -> None:
        result = self.build("--- page 1 ---\na\n\n--- page 2 ---\nb\n\n--- page 3 ---\nc\n",
                            {1: BOOK, 2: BOOK, 3: (600.0, 400.0)})
        document = docx.Document(str(result.path))
        self.assertEqual([(round(s.page_width.pt), round(s.page_height.pt)) for s in document.sections],
                         [(391, 607), (391, 607), (600, 400)])

    def test_unknown_page_sizes_use_the_default(self) -> None:
        document = docx.Document(str(self.build("--- page 1 ---\na\n", {}).path))
        self.assertEqual(round(document.sections[0].page_width.pt), round(book_style.DEFAULT_PAGE_PT[0]))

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
        self.assertEqual(book_style.pdf_page_sizes(Path(self._tmp.name) / "missing.pdf"), {})


if __name__ == "__main__":
    unittest.main()
