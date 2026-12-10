import difflib
import unittest
from unittest import mock

from pdf_extractor.core.types import Candidate
from pdf_extractor.scoring.score import (
    agreement,
    completeness,
    pairwise_min_agreement,
    pick_winner,
    score_candidates,
    script_validity,
    similarity,
)

WEIGHTS = {"script_validity": 0.40, "completeness": 0.30, "agreement": 0.30}


class ScriptValidityTests(unittest.TestCase):
    def test_plain_latin_is_fully_valid(self) -> None:
        self.assertEqual(script_validity("Hello, world."), 1.0)

    def test_devanagari_and_iast_are_valid(self) -> None:
        self.assertEqual(script_validity("धर्मक्षेत्रे कुरुक्षेत्रे"), 1.0)
        self.assertEqual(script_validity("dharmakṣetre yoga"), 1.0)

    def test_replacement_character_counts_against_it(self) -> None:
        self.assertAlmostEqual(script_validity("abc�"), 0.75)

    def test_private_use_characters_count_against_it(self) -> None:
        self.assertAlmostEqual(script_validity("ab"), 2 / 3)

    def test_unexpected_script_counts_against_it(self) -> None:
        # Cyrillic is outside the expected scripts
        self.assertAlmostEqual(script_validity("abЖЖ"), 0.5)

    def test_whitespace_is_not_counted(self) -> None:
        self.assertEqual(script_validity("a b\tc\n"), 1.0)

    def test_empty_text_is_valid_by_definition(self) -> None:
        self.assertEqual(script_validity(""), 1.0)


class CompletenessTests(unittest.TestCase):
    def test_longest_is_one(self) -> None:
        self.assertEqual(completeness("abcd", 4), 1.0)

    def test_shorter_is_proportional(self) -> None:
        self.assertEqual(completeness("ab", 4), 0.5)

    def test_capped_at_one(self) -> None:
        self.assertEqual(completeness("abcdef", 4), 1.0)

    def test_zero_when_nothing_to_compare(self) -> None:
        self.assertEqual(completeness("", 0), 0.0)


class AgreementTests(unittest.TestCase):
    def test_identical_is_one(self) -> None:
        self.assertEqual(agreement("abc", ["abc"]), 1.0)

    def test_no_others_is_zero(self) -> None:
        self.assertEqual(agreement("abc", []), 0.0)

    def test_mean_over_others(self) -> None:
        value = agreement("abcd", ["abcd", "wxyz"])
        self.assertAlmostEqual(value, (1.0 + 0.0) / 2)


class ScoreCandidatesTests(unittest.TestCase):
    def test_score_is_weighted_sum_of_components(self) -> None:
        texts = {"a": ("pymupdf", "hello world"), "b": ("pdfplumber", "hello world")}
        out = score_candidates(texts, WEIGHTS)
        first = out[0]
        expected = 0.40 * 1.0 + 0.30 * 1.0 + 0.30 * 1.0
        self.assertAlmostEqual(first.score, expected)
        self.assertEqual(set(first.components), {"script_validity", "completeness", "agreement"})

    def test_weights_are_normalized_to_sum_to_one(self) -> None:
        texts = {"a": ("pymupdf", "abc"), "b": ("pdfplumber", "abc")}
        doubled = {k: v * 2 for k, v in WEIGHTS.items()}
        a = score_candidates(texts, WEIGHTS)[0].score
        b = score_candidates(texts, doubled)[0].score
        self.assertAlmostEqual(a, b)

    def test_order_follows_input(self) -> None:
        texts = {"z": ("pypdf", "abc"), "a": ("pymupdf", "abc")}
        self.assertEqual([c.id for c in score_candidates(texts, WEIGHTS)], ["z", "a"])

    def test_zero_total_weight_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            score_candidates({"a": ("x", "abc")}, {"script_validity": 0, "completeness": 0, "agreement": 0})

    def test_corrupted_candidate_scores_lower(self) -> None:
        clean = "धर्मक्षेत्रे कुरुक्षेत्रे समवेता युयुत्सवः"
        corrupt = "धर्मक्षेत्रे ��� समवेता"
        texts = {"clean": ("pdfplumber", clean), "corrupt": ("pymupdf", corrupt)}
        scored = {c.id: c.score for c in score_candidates(texts, WEIGHTS)}
        self.assertGreater(scored["clean"], scored["corrupt"])


class PickWinnerTests(unittest.TestCase):
    def cand(self, cid: str, score: float, text: str = "x") -> Candidate:
        return Candidate(id=cid, library=cid, text=text, score=score)

    def test_highest_score_wins(self) -> None:
        winner = pick_winner([self.cand("a", 0.5), self.cand("b", 0.8)])
        self.assertIsNotNone(winner)
        assert winner is not None
        self.assertEqual(winner.id, "b")

    def test_tie_goes_to_the_earlier_candidate(self) -> None:
        winner = pick_winner([self.cand("a", 0.5), self.cand("b", 0.5)])
        assert winner is not None
        self.assertEqual(winner.id, "a")

    def test_empty_text_never_wins(self) -> None:
        winner = pick_winner([self.cand("a", 0.9, text=""), self.cand("b", 0.1)])
        assert winner is not None
        self.assertEqual(winner.id, "b")

    def test_none_when_nothing_has_text(self) -> None:
        self.assertIsNone(pick_winner([self.cand("a", 0.9, text="")]))
        self.assertIsNone(pick_winner([]))


class PairwiseAgreementTests(unittest.TestCase):
    def test_identical_texts_agree_fully(self) -> None:
        self.assertEqual(pairwise_min_agreement(["abc", "abc"]), 1.0)

    def test_lowest_pair_is_reported(self) -> None:
        self.assertAlmostEqual(pairwise_min_agreement(["abcd", "abcd", "wxyz"]), 0.0)

    def test_fewer_than_two_non_empty_is_full_agreement(self) -> None:
        self.assertEqual(pairwise_min_agreement(["abc", ""]), 1.0)
        self.assertEqual(pairwise_min_agreement([]), 1.0)



def _reference_script_validity(text: str) -> float:
    """The original character-by-character implementation, kept to prove the regex version gives the same result."""
    ranges = ((0x20, 0x7E), (0xA0, 0x24F), (0x900, 0x97F), (0x1CD0, 0x1CFF), (0xA8E0, 0xA8FF), (0x1E00, 0x1EFF),
              (0x2000, 0x206F))
    counted = valid = 0
    for ch in text:
        if ch.isspace():
            continue
        counted += 1
        code = ord(ch)
        if code == 0xFFFD or 0xE000 <= code <= 0xF8FF:
            continue
        if any(lo <= code <= hi for lo, hi in ranges):
            valid += 1
    return 1.0 if counted == 0 else valid / counted


class FastPathTests(unittest.TestCase):
    def test_script_validity_matches_the_reference_implementation(self) -> None:
        samples = ["धर्मक्षेत्रे कुरुक्षेत्रे", "ātman\u00a0brahman", "a\u3000b\u2003c", "x\ufffdy\ue000z",
                   "Привет мир", "日本語 text", "\u1cd0\ua8e0\u2026 ok", "", "   \n\t"]
        for text in samples:
            self.assertAlmostEqual(script_validity(text), _reference_script_validity(text), msg=repr(text))

    def test_identical_texts_skip_difflib(self) -> None:
        with mock.patch("difflib.SequenceMatcher") as matcher:
            self.assertEqual(similarity("same text", "same text"), 1.0)
            matcher.assert_not_called()

    def test_each_pair_is_compared_once_in_either_order(self) -> None:
        a, b = "the soul is eternal unique-pair-1", "the soul is eternal unique-pair-2"
        with mock.patch("difflib.SequenceMatcher", wraps=difflib.SequenceMatcher) as matcher:
            first = similarity(a, b)
            self.assertEqual(similarity(b, a), first)
            self.assertEqual(pairwise_min_agreement([a, b]), first)
            self.assertEqual(matcher.call_count, 1)


if __name__ == "__main__":
    unittest.main()
