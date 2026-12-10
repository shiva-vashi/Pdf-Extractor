import unittest

from pdf_extractor.publishing.book_structure import (BODY, ENTRY, FOLIO, HEADING, RUNNING, SUBHEADING, SUBTITLE, TITLE, VERSE, Para, label_of,
                            blocks_of, lay_out, norm, split_pages)


def kinds(paras: list[Para]) -> list[tuple[str, str]]:
    return [(p.kind, p.text) for p in paras]


def page(*lines: str, folio: str = "") -> str:
    return "\n".join(lines) + (f"\n\n{folio}" if folio else "")


class HelperTests(unittest.TestCase):
    def test_norm_keeps_only_plain_letters(self) -> None:
        self.assertEqual(norm("31. Sattvaguṇa — Nature & Effects (117)"), "sattvagunanatureeffects")
        self.assertEqual(norm("॥ ॐ ॥"), "")

    def test_labels_are_numbers_or_letters_with_or_without_brackets(self) -> None:
        self.assertEqual([label_of(s) for s in ("40. Negation", "(a) Annamaya", "b) Prana", "Glory")],
                         ["40", "a", "b", ""])


class NoContentsTests(unittest.TestCase):
    def test_a_book_without_contents_gets_page_numbers_running_headers_and_verses_only(self) -> None:
        pages = {n: page("Vivekacudamani", "", f"some text on page {n}", folio=str(n)) for n in range(1, 4)}
        pages[4] = "धर्मक्षेत्रे कुरुक्षेत्रे\nसमवेता युयुत्सवः"
        layout = lay_out(pages)
        self.assertEqual(kinds(layout[2]), [(RUNNING, "Vivekacudamani"), (BODY, "some text on page 2"), (FOLIO, "2")])
        self.assertEqual(layout[4][0].kind, VERSE)
        self.assertFalse(any(p.kind in (HEADING, ENTRY) for paras in layout.values() for p in paras))

    def test_a_one_line_or_empty_page_is_plain(self) -> None:
        self.assertEqual(lay_out({1: "12", 2: ""}), {1: [Para("12")], 2: [Para("")]})

    def test_a_first_line_seen_on_fewer_than_three_pages_is_body_text(self) -> None:
        layout = lay_out({1: "Chapter notes\n\ntext", 2: "Chapter notes\n\nmore"})
        self.assertEqual(layout[1][0].kind, BODY)


class ContentsTests(unittest.TestCase):
    """A small book: contents on pages 1-2, the printed page number is the PDF page minus 2."""

    def setUp(self) -> None:
        self.pages = {
            1: page("~", "Contents", "", "Sec. Verses Pages", "Introduction i", "1. Devoted Dedication 1 1",
                    "2. Glory of Spiritual Life 2-4 2", "3. Negation of the Kośas"),
            2: page("a) Annamaya kośa (Food sheath) 5 3", "b) Prāṇamaya kośa 6 3", "4. Lost Chapter 7 40"),
            3: page("~", "Introduction", "", "The study of any science", folio="i"),
            4: page("॥ ॐ ॥", "1. Devoted Dedication", "", "verse text", folio="2"),
            5: page("~", "2. Glory of Spiritual", "Life", "(2-4)", "", "body text", folio="3"),
            6: page("Glory of Spiritual Life", "", "3. Negation of the Kośas", "", "(a) Annamaya kośa (Food sheath)",
                    "", "text", "", "text", "", "(b) Prāṇamaya kośa", "", "text", folio="4"),
        }
        self.layout = lay_out(self.pages)
        self.anchors = {p.anchor: n for n, paras in self.layout.items() for p in paras if p.anchor}

    def entry(self, text: str) -> Para:
        return next(p for p in self.layout[1] + self.layout[2] if p.kind == ENTRY and p.text == text)

    def test_contents_pages_become_a_title_and_linked_entries_with_their_page_numbers(self) -> None:
        self.assertEqual(kinds(self.layout[1])[:4],
                         [(BODY, "~"), (TITLE, "Contents"), (BODY, "Sec. Verses Pages"), (ENTRY, "Introduction")])
        self.assertEqual(self.entry("1. Devoted Dedication 1").page_ref, "1")
        self.assertEqual(self.entry("3. Negation of the Kośas").page_ref, "")  # an entry without a page number

    def test_each_entry_links_to_its_heading_on_the_page_its_number_is_printed_on(self) -> None:
        targets = {p.text: self.anchors.get(p.link) for p in self.layout[1] + self.layout[2] if p.kind == ENTRY}
        self.assertEqual(targets, {"Introduction": 3, "1. Devoted Dedication 1": 4, "2. Glory of Spiritual Life 2-4": 5,
                                   "3. Negation of the Kośas": 6, "a) Annamaya kośa (Food sheath) 5": 6,
                                   "b) Prāṇamaya kośa 6": 6, "4. Lost Chapter 7": None})

    def test_headings_are_marked_with_the_verse_range_under_them(self) -> None:
        self.assertEqual(kinds(self.layout[5])[1:3], [(HEADING, "2. Glory of Spiritual\nLife"), (SUBTITLE, "(2-4)")])
        self.assertEqual(kinds(self.layout[4])[:2], [(VERSE, "॥ ॐ ॥"), (HEADING, "1. Devoted Dedication")])

    def test_lettered_sub_entries_are_subheadings_found_anywhere_on_their_page(self) -> None:
        self.assertEqual([(k, t) for k, t in kinds(self.layout[6]) if k in (HEADING, SUBHEADING, RUNNING)],
                         [(RUNNING, "Glory of Spiritual Life"), (HEADING, "3. Negation of the Kośas"),
                          (SUBHEADING, "(a) Annamaya kośa (Food sheath)"), (SUBHEADING, "(b) Prāṇamaya kośa")])

    def test_roman_page_numbers_match_only_printed_roman_numbers(self) -> None:
        self.assertEqual(self.layout[3][-1], Para("i", FOLIO))
        self.assertEqual(self.layout[3][0], Para("~"))  # "~" is too short to be a running header

    def test_an_entry_whose_heading_isnt_found_links_to_the_top_of_its_page(self) -> None:
        pages = {1: page("Contents", "1. Gross Body 1", "2. Subtle Body 2"),
                 2: page("Gross Body", "", "text", folio="1"), 3: page("unrelated text", "", "more", folio="2")}
        layout = lay_out(pages)
        links = [p.link for p in layout[1] if p.kind == ENTRY]
        self.assertEqual(links[1], "page_3")
        self.assertEqual(layout[3][0], Para("unrelated text", BODY, anchor="page_3"))

    def test_a_missing_heading_on_a_page_that_already_has_a_bookmark_reuses_it(self) -> None:
        pages = {1: page("Contents", "1. Gross Body 1", "2. Subtle Body 1"), 2: page("1. Gross Body", "", "text", folio="1"),
                 3: page("x", "", "y", folio="2")}
        layout = lay_out(pages)
        links = [p.link for p in layout[1] if p.kind == ENTRY]
        self.assertEqual(links, ["chapter_1", "chapter_1"])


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


if __name__ == "__main__":
    unittest.main()
