import unittest

from pdf_extractor.scoring.normalize import normalize


class NormalizeTests(unittest.TestCase):
    def test_nfc_composes_combining_marks(self) -> None:
        decomposed = "é"  # e + combining acute
        self.assertEqual(normalize(decomposed), "é")

    def test_line_endings_become_lf(self) -> None:
        self.assertEqual(normalize("a\r\nb\rc"), "a\nb\nc")

    def test_control_characters_are_removed_but_tabs_and_newlines_kept(self) -> None:
        self.assertEqual(normalize("a\x00b\tc\nd\x07"), "ab\tc\nd")

    def test_hyphenated_line_break_is_joined(self) -> None:
        self.assertEqual(normalize("compu-\nter"), "computer")

    def test_runs_of_spaces_collapse_and_lines_are_trimmed(self) -> None:
        self.assertEqual(normalize("  a   b \n\t c  "), "a b\nc")

    def test_blank_line_runs_are_capped_at_one_blank_line(self) -> None:
        self.assertEqual(normalize("a\n\n\n\nb"), "a\n\nb")

    def test_empty_and_whitespace_only(self) -> None:
        self.assertEqual(normalize(""), "")
        self.assertEqual(normalize(" \n\t "), "")


if __name__ == "__main__":
    unittest.main()
