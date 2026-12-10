import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.publishing import book_style
from pdf_extractor.publishing.html_book import write_html

BOOK = (391.0, 607.0)


class _Collect(HTMLParser):
    """Element ids, link targets and the classes of the page sections."""

    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.hrefs: list[str] = []
        self.pages: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        if found.get("id"):
            self.ids.append(found["id"] or "")
        if tag == "a" and found.get("href"):
            self.hrefs.append(found["href"] or "")
        if tag == "section":
            self.pages.append(found.get("class") or "")


class WriteHtmlTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name) / "gita"
        self.folder.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self, combined: str, sizes: dict[int, tuple[float, float]]) -> tuple[str, _Collect]:
        (self.folder / "combined.txt").write_text(combined, encoding="utf-8")
        result = write_html(self.folder, "gita", sizes)
        html = result.path.read_text("utf-8")
        parsed = _Collect()
        parsed.feed(html)
        return html, parsed

    def test_each_book_page_is_a_printed_page_at_its_own_size_with_text_kept_as_unicode(self) -> None:
        html, parsed = self.build("--- page 1 ---\nविवेकचूडामणि <b>\n\n--- page 2 (no text) ---\n\n"
                                  "--- page 3 ---\nThe study of any science\n", {1: BOOK, 2: (432.0, 648.0)})
        # page 3 has no size of its own: the default, 6 x 9 inches, the same as page 2
        self.assertEqual(parsed.pages, ["page s0", "page s1", "page s1"])
        self.assertIn("@page s0 { size: 391pt 607pt; margin: 0; }", html)
        self.assertIn("विवेकचूडामणि &lt;b&gt;", html)  # the browser shapes it; the text is escaped, never markup
        self.assertIn(f'"{book_style.DEVANAGARI_FONT}"', html)
        self.assertEqual(parsed.ids, ["page-1", "page-2", "page-3"])

    def test_contents_entries_link_to_their_chapter_headings(self) -> None:
        _, parsed = self.build("--- page 1 ---\nContents\n\nIntroduction 1\n1. Glory of Spiritual Life 3\n\n"
                               "--- page 2 ---\nIntroduction\n\nsome text\n\n1\n"
                               "\n--- page 3 ---\n1. Glory of Spiritual Life\n\nmore text\n\n3\n",
                               {1: BOOK, 2: BOOK, 3: BOOK})
        self.assertTrue(parsed.hrefs)
        for href in parsed.hrefs:
            self.assertIn(href.removeprefix("#"), parsed.ids)

    def test_verse_pages_are_set_like_the_printed_book(self) -> None:
        html, _ = self.build("--- page 15 ---\n1. Devoted Dedication\n\nसर्ववेदान्तसिद्धान्तगोचरं तमगोचरम् ।\n\n"
                             "sarvavedāntasiddhāntagocaraṁ tamagocaram. (1)\n\n"
                             "1. My salutation to Śrī Sadguru Govinda.\n\n"
                             "It is very well-known that Śrī Śaṅkarācārya was a disciple of Śrī Govindapāda, who\n"
                             "is traditionally believed to have been the disciple of Śrī Gauḍapāda of the Kārikā\n"
                             "fame, and he turns to him in the opening verse before he begins and call himself an\n\n"
                             "1\n\n--- page 16 ---\ntext\n\n2\n", {15: BOOK, 16: BOOK})
        self.assertIn("<i>sarvavedāntasiddhāntagocaraṁ tamagocaram.</i> <span>(1)</span>", html)
        self.assertIn("1. <i>My salutation to Śrī Sadguru Govinda.</i>", html)
        self.assertIn('class="runs-on"', html)  # its last line is justified: the sentence carries on over the page
        self.assertIn("text-align: right\">1</footer>", html)  # page 1: a recto, its number on the right
        self.assertIn("text-align: left\">2</footer>", html)
        self.assertIn("fitPages", html)  # pages taller than estimated are tightened in the browser

    def test_a_contents_with_verses_is_a_table(self) -> None:
        html, _ = self.build("--- page 1 ---\nContents\n\nSec. Verses Pages\nIntroduction i\n1. Devoted Dedication 1 1\n"
                             "4. Miseries of The Unspiritual Man 4 - 7 10\n", {1: BOOK})
        self.assertIn('<span class="verses">4 - 7</span><span class="ref">10</span>', html)
        self.assertIn('<span class="label">Sec.</span><span class="title"></span><span class="verses">Verses</span>',
                      html)

    def test_list_items_hang_their_label_and_justify_their_text(self) -> None:
        html, _ = self.build("--- page 1 ---\nWhat is Its nature?\n\n(1) Of infinite Knowledge (akhandabodham) - That,\n"
                             "because of which, all other knowledges are possible is called\npure Knowledge.\n",
                             {1: BOOK})
        self.assertRegex(html, r'<p class="list_item" style="[^"]*text-align: justify"><span class="label">\(1\)</span>'
                               r'Of infinite Knowledge \(akhandabodham\) - That, because of which')
        self.assertIn(f"padding-left: {book_style.LIST_HANG_EM}em", html)

    def test_a_locked_file_asks_to_close_it(self) -> None:
        (self.folder / "combined.txt").write_text("--- page 1 ---\ntext\n", encoding="utf-8")
        with mock.patch("pdf_extractor.publishing.html_book.write_text", side_effect=PermissionError("in use")), \
                self.assertRaisesRegex(PdfError, "close it"):
            write_html(self.folder, "gita", {})


if __name__ == "__main__":
    unittest.main()
