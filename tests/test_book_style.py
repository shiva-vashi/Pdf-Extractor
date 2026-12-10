import unittest

from pdf_extractor.publishing import book_style
from pdf_extractor.publishing.book_structure import ENTRY, FOLIO, HEADING, RUNNING, Para
from pdf_extractor.publishing.book_style import book_font_size, fit_size, flows, shown

BOOK = (391.0, 607.0)
TOP = book_style.FONT_SIZES_PT[0]  # the largest book size


def body(*texts: str) -> list[Para]:
    return [Para(text) for text in texts]


class FitTests(unittest.TestCase):
    def test_a_short_page_keeps_the_book_size(self) -> None:
        self.assertEqual(fit_size(body("short page"), BOOK, 10.0), 10.0)

    def test_an_overfull_page_is_set_smaller_but_never_below_the_minimum(self) -> None:
        page = body(*["x" * 60 + "\n" + "y" * 20] * 25)
        self.assertLess(fit_size(page, BOOK, 10.0), 10.0)
        self.assertEqual(fit_size(body(*["z" * 60] * 500), BOOK, 10.0), book_style.MIN_FONT_SIZE_PT)

    def test_devanagari_lines_take_more_room(self) -> None:
        latin, deva = body(*["a" * 40] * 30), body(*["अ" * 40] * 30)
        self.assertGreater(book_style.text_height(deva, 10, 300), book_style.text_height(latin, 10, 300))

    def test_book_size_is_the_largest_that_nearly_every_page_fits(self) -> None:
        normal = (body(*["word " * 12] * 18), BOOK)
        crowded = (body(*["word " * 12] * 40), BOOK)
        self.assertEqual(book_font_size([normal] * 99 + [crowded]), TOP)  # a few outliers are allowed
        self.assertLess(book_font_size([normal] * 90 + [crowded] * 10), TOP)
        self.assertEqual(book_font_size([(body(*["word " * 12] * 400), BOOK)]), book_style.FONT_SIZES_PT[-1])

    def test_larger_headings_are_measured_at_their_own_size(self) -> None:
        line = "a heading of a few words"
        self.assertGreater(book_style.text_height([Para(line, HEADING)], 10, 300), book_style.text_height(body(line), 10, 300))

    def test_running_headers_and_page_numbers_take_no_room_in_the_text(self) -> None:
        self.assertEqual(book_style.text_height([Para("Vivekacudamani", RUNNING), Para("184", FOLIO)], 10, 300), 0.0)

    def test_prose_is_measured_with_room_for_word_wrapping(self) -> None:
        prose = Para(("word " * 13 + "\n") * 9 + "last")
        listed = Para(prose.text.replace("word ", "item ", 1) + "\n" + "x" * 5)  # a short line: keeps its lines
        self.assertTrue(book_style.flows(prose))
        self.assertGreater(book_style.text_height([prose], 10, 300),
                           book_style.text_height([Para(" ".join(prose.text.split()), book_style.BODY)], 10, 300) * 0.99)
        self.assertFalse(book_style.flows(listed))

    def test_contents_entries_have_no_gap_between_them(self) -> None:
        entries = [Para("1. Devoted Dedication", ENTRY, page_ref="1")] * 2
        self.assertLess(book_style.text_height(entries, 10, 300), book_style.text_height(body(*["x"] * 2), 10, 300))


class SpreadTests(unittest.TestCase):
    def test_a_well_filled_page_opens_its_spacing_to_fill_the_page_up_to_a_limit(self) -> None:
        width, height = BOOK[0] - 2 * book_style.MARGIN_PT, (BOOK[1] - 2 * book_style.MARGIN_PT) * book_style.FILL_LIMIT
        page = body(*["x" * 40] * 25)
        factor = book_style.spread(page, BOOK, 10.0)
        self.assertGreater(factor, 1.0)
        self.assertAlmostEqual(book_style.text_height(page, 10.0, width) * factor, height, delta=1)
        self.assertEqual(book_style.spread(body(*["x" * 40] * 17), BOOK, 10.0), book_style.MAX_SPREAD)

    def test_a_short_or_full_page_keeps_normal_spacing(self) -> None:
        self.assertEqual(book_style.spread(body("the last few lines of a chapter"), BOOK, 10.0), 1.0)
        self.assertEqual(book_style.spread(body(*["x" * 40] * 60), BOOK, 10.0), 1.0)
        self.assertEqual(book_style.spread([Para("184", FOLIO)], BOOK, 10.0), 1.0)


class FlowTests(unittest.TestCase):
    def test_prose_flows_into_one_justified_paragraph(self) -> None:
        prose = Para("When this state is veiled by tamas and disturbed by\nrajas, the mind starts seeing things other than\n"
                     "Reality.")
        self.assertTrue(flows(prose))
        self.assertEqual(shown(prose),
                         "When this state is veiled by tamas and disturbed by rajas, the mind starts seeing things "
                         "other than Reality.")

    def test_short_lines_such_as_a_title_page_keep_their_lines(self) -> None:
        self.assertFalse(flows(Para("VIVEKACŪDĀMANI\nविवेकचूडामणि")))

    def test_verses_lists_and_other_kinds_keep_their_lines(self) -> None:
        verse = Para("sattvam visuddham jalavattathapi tabhyam militva,\nyatratmabimbah pratibimbitah san. (117)")
        listed = Para("(1) absence of right judgement and contrary judgement\n(2) doubt\n(3) want of belief")
        for para in (verse, listed, Para("one line only"), Para("Vivekacudamani\nsecond line", RUNNING)):
            with self.subTest(para.text[:20]):
                self.assertFalse(flows(para))
                self.assertEqual(shown(para), para.text)

    def test_a_line_joined_at_a_hyphenated_word_doesnt_stop_prose_flowing(self) -> None:
        # Vivekacudamani p. 356: "vijñāna-" / "ghanam" was joined, making the first line two printed lines long.
        item = Para("(5) Homogeneous mass of pure Knowledge (vijñānaghanam) - Knowledge of things varies according to\n"
                    "the things. This is the Knowledge because of which all\nother knowledges are possible. This is "
                    "objectless\nKnowledge Absolute.")
        self.assertTrue(flows(item))

    def test_a_prose_paragraph_starting_with_a_label_is_a_list_item(self) -> None:
        for label in ("(1)", "12.", "(a)", "b)", "(iv)"):
            item = Para(f"{label} Of infinite Knowledge (akhandabodham) - That,\nbecause of which, all other "
                        "knowledges are possible is called\npure Knowledge.")
            with self.subTest(label):
                self.assertEqual(book_style.list_label(item), label)
                self.assertEqual(book_style.list_item_text(item)[:19], "Of infinite Knowled")
        listed = Para("(1) absence of right judgement and contrary judgement\n(2) doubt\n(3) want of belief")
        for para in (listed, Para("209. Nor can the anandamaya kosa be the supreme Self because it has\nattributes "
                                  "which are ever-changing. It is a modification of prakrti.")):
            with self.subTest(para.text[:10]):
                self.assertEqual(book_style.list_label(para), "")  # short lines, or a verse's number

    def test_a_list_item_is_measured_without_its_hanging_indent(self) -> None:
        text = "Since it has conditionings - It is limited, conditioned, it is not constant. " * 3
        self.assertGreater(book_style.text_height([Para("(a) " + text + "\nend.")], 10, 300),
                           book_style.text_height([Para("And " + text + "\nend.")], 10, 300))


if __name__ == "__main__":
    unittest.main()
