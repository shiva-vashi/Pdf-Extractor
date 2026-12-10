import unittest

from pdf_extractor.publishing.book_structure import BODY, ENTRY, HEADING, VERSE, Para
from pdf_extractor.publishing.page_roles import (COLUMN_HEADS, INVOCATION, LIST_ITEM, PROSE, TRANSLATION,
                                                 TRANSLITERATION, VERSE_TEXT, continues, entry_columns, folio_side,
                                                 has_verses_column, place_page, printed_number)

PROSE_1 = ("It is very well-known that Śrī Śaṅkarācārya was a disciple\nof Śrī Govindapāda, who is traditionally "
           "believed to have been\nthe disciple of Śrī Gauḍapāda of the Kārikā fame.")
PROSE_2 = ("The verse can be interpreted in two possible ways. As a\nmortal's physical act of prostration unto a "
           "finite Guru, it has\nalready been interpreted.")


class FolioTests(unittest.TestCase):
    def test_the_page_number_sits_on_the_outer_edge(self) -> None:
        self.assertEqual([folio_side(f, 99) for f in ("1", "16", "iii", "iv")], ["right", "left", "right", "left"])
        self.assertEqual((folio_side("", 15), folio_side("", 40)), ("right", "left"))  # unnumbered: PDF place

    def test_roman_numerals(self) -> None:
        self.assertEqual([printed_number(f) for f in ("ix", "xiv", "xl", "x7")], [9, 14, 40, None])


class PlacePageTests(unittest.TestCase):
    def test_a_verse_commentary_page(self) -> None:
        paras = [Para("॥ ॐ ॥", VERSE), Para("1. Devoted Dedication", HEADING, anchor="chapter_1"),
                 Para("सर्ववेदान्तसिद्धान्तगोचरं तमगोचरम् ।\nगोविन्दं परमानन्दं सद्गुरुं प्रणतोऽस्म्यहम् ॥ १ ॥", VERSE),
                 Para("sarvavedāntasiddhāntagocaraṁ tamagocaram,\ngovindaṁ paramānandaṁ sadguruṁ praṇato'smyaham. (1)"),
                 Para("1. My salutation to Śrī Sadguru Govinda who is of the nature of Bliss\nAbsolute, who can be "
                      "known only through the import of the essence."),
                 Para(PROSE_1), Para(PROSE_2)]
        placed = place_page(paras, continued=False)
        self.assertEqual([p.role for p in placed], [INVOCATION, "other", VERSE_TEXT, TRANSLITERATION, TRANSLATION,
                                                    PROSE, PROSE])
        self.assertEqual([p.indent for p in placed], [False] * 6 + [True])  # first after the verse block: flush

    def test_a_transliteration_split_before_its_verse_number_still_leads_to_its_translation(self) -> None:
        paras = [Para("अयं श्लोकः उदाहरणार्थं लिखितः\nद्वितीया पङ्क्तिरपि तथैव ।", VERSE),
                 Para("ayaṁ ślokaḥ udāharaṇārthaṁ likhitaḥ,\ndvitīyā paṅktirapi tathaiva,"),
                 Para("antimā paṅktiḥ pṛthak paṭhitā. (4)"),
                 Para("4. This verse is written as an example, and its second line is the same;\nits last line was "
                      "read apart from the others.")]
        self.assertEqual([p.role for p in place_page(paras, False)],
                         [VERSE_TEXT, TRANSLITERATION, TRANSLITERATION, TRANSLATION])

    def test_labelled_prose_paragraphs_are_list_items_and_the_text_after_them_is_indented(self) -> None:
        item = "The first reason (a term) - The text of the item runs on,\nover a second full line of prose."
        paras = [Para(f"(a) {item}"), Para(f"(b) {item}"), Para(PROSE_2)]
        placed = place_page(paras, False)
        self.assertEqual([p.role for p in placed], [LIST_ITEM, LIST_ITEM, PROSE])
        self.assertEqual([p.indent for p in placed], [False, False, True])
        self.assertEqual([p.role for p in place_page([Para(f"1. {item}"), Para(f"2. {item}")], False)],
                         [LIST_ITEM, LIST_ITEM])

    def test_a_pages_only_numbered_paragraph_is_a_translation_whose_verse_is_elsewhere(self) -> None:
        translation = Para("12. The translation of a verse printed on the page before, which starts\nwith the "
                           "verse's number like a numbered list item would.")
        self.assertEqual([p.role for p in place_page([translation, Para(PROSE_2)], False)], [PROSE, PROSE])
        self.assertEqual(place_page([Para("(c) The third reason, the only item of its list on this page,\ncarried "
                                          "over from the page before.")], False)[0].role, LIST_ITEM)

    def test_a_page_that_continues_the_one_before_starts_flush(self) -> None:
        lower = Para("which is to tread the path of discriminative analysis. This example, famous in\nliterature "
                     "of Vedānta, is given by Śaṅkara only to remind us how and in what way.")
        self.assertFalse(place_page([lower, Para(PROSE_2)], continued=False)[0].indent)
        self.assertFalse(place_page([Para(PROSE_2)], continued=True)[0].indent)
        self.assertTrue(place_page([Para(PROSE_2)], continued=False)[0].indent)

    def test_a_page_runs_on_when_its_last_paragraph_doesnt_end_its_sentence(self) -> None:
        self.assertTrue(continues([Para(PROSE_1), Para("The hasty convert to Vedānta suddenly finds it very\n"
                                                       "convenient to give up and call himself an")]))
        self.assertFalse(continues([Para(PROSE_1)]))
        self.assertFalse(continues([Para(PROSE_1, BODY), Para("॥ १ ॥", VERSE)]))


class ContentsTests(unittest.TestCase):
    ENTRIES = [Para("Introduction", ENTRY, page_ref="i"), Para("1. Devoted Dedication 1", ENTRY, page_ref="1"),
               Para("4. Miseries of The Unspiritual Man 4 - 7", ENTRY, page_ref="10")]

    def test_entries_split_into_label_title_verses_and_page(self) -> None:
        self.assertTrue(has_verses_column(self.ENTRIES))
        cols = entry_columns(self.ENTRIES[2], verses_column=True)
        self.assertEqual((cols.label, cols.title, cols.verses, cols.page),
                         ("4.", "Miseries of The Unspiritual Man", "4 - 7", "10"))
        self.assertEqual(entry_columns(self.ENTRIES[0], True).title, "Introduction")

    def test_a_title_ending_in_a_number_keeps_it_when_the_contents_lists_no_verses(self) -> None:
        entries = [Para("1. Chapter One", ENTRY, page_ref="3"), Para("2. The 7 Steps", ENTRY, page_ref="9"),
                   Para("3. Appendix 2", ENTRY, page_ref="20")]
        self.assertFalse(has_verses_column(entries))
        self.assertEqual(entry_columns(entries[2], False).title, "Appendix 2")

    def test_the_column_headings_above_the_first_entry(self) -> None:
        placed = place_page([Para("Contents", "title"), Para("Sec. Verses Pages"), *self.ENTRIES], continued=False)
        self.assertEqual(placed[1].role, COLUMN_HEADS)


if __name__ == "__main__":
    unittest.main()
