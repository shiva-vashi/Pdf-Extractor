"""Scores one page's candidates and picks the winner. The formula is documented in docs/reference/scoring.md.

    score = w_script * script_validity + w_completeness * completeness + w_agreement * agreement

Each component is in [0, 1]. The weights come from config.json and are normalized to sum to 1.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from functools import lru_cache

from pdf_extractor.core.types import Candidate

# Characters a candidate may contain and still be "valid": ASCII letters, digits and common punctuation; Latin
# letters with diacritics (IAST); Devanagari (U+0900-097F), Devanagari extended, and the Vedic extensions.
# Everything else that is not whitespace counts against script validity.
_VALID_RANGES: tuple[tuple[int, int], ...] = (
    (0x0020, 0x007E),  # ASCII printable
    (0x00A0, 0x024F),  # Latin-1 Supplement and Latin Extended-A/B (IAST diacritics)
    (0x0900, 0x097F),  # Devanagari
    (0x1CD0, 0x1CFF),  # Devanagari Vedic extensions
    (0xA8E0, 0xA8FF),  # Devanagari extended
    (0x1E00, 0x1EFF),  # Latin Extended Additional (IAST dots and macrons)
    (0x2000, 0x206F),  # General punctuation (quotes, dashes, ellipsis)
)
_NOT_VALID = re.compile("[^" + "".join(f"\\U{lo:08X}-\\U{hi:08X}" for lo, hi in _VALID_RANGES) + "]")
_WHITESPACE = re.compile(r"\s+")


def script_validity(text: str) -> float:
    """Share of non-whitespace characters that belong to an expected script or to common punctuation.

    Replacement characters (U+FFFD), private-use characters and characters from unexpected scripts count
    against it. Returns 1.0 for an empty text, so an empty candidate is scored by the other components.
    """
    visible = _WHITESPACE.sub("", text)
    if not visible:
        return 1.0
    # U+FFFD and the private-use area lie outside every valid range, so they count as invalid here too.
    return 1.0 - len(_NOT_VALID.findall(visible)) / len(visible)


def completeness(text: str, longest: int) -> float:
    """Length relative to the longest candidate on the page, capped at 1. 0 when every candidate is empty."""
    if longest <= 0:
        return 0.0
    return min(1.0, len(text) / longest)


@lru_cache(maxsize=64)
def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def similarity(a: str, b: str) -> float:
    """difflib's ratio (0 to 1) of two texts. Identical texts are 1.0 without running difflib, and each pair is
    computed once per page: the cache serves the agreement score and the conflict check alike, in either order.
    difflib is quadratic in the text length, so on a dense page this is most of the run time."""
    if a == b:
        return 1.0
    return _ratio(a, b) if a <= b else _ratio(b, a)


def agreement(text: str, others: Sequence[str]) -> float:
    """Mean similarity (0 to 1) to the other candidates. 0 when there are none to compare."""
    if not others:
        return 0.0
    ratios = [similarity(text, other) for other in others]
    return sum(ratios) / len(ratios)


def pairwise_min_agreement(texts: Sequence[str]) -> float:
    """The lowest similarity between any two non-empty candidates. 1.0 when fewer than two are non-empty."""
    non_empty = [t for t in texts if t]
    if len(non_empty) < 2:
        return 1.0
    worst = 1.0
    for i, a in enumerate(non_empty):
        for b in non_empty[i + 1:]:
            worst = min(worst, similarity(a, b))
    return worst


def score_candidates(texts: dict[str, tuple[str, str]], weights: dict[str, float]) -> list[Candidate]:
    """Score every candidate. `texts` maps candidate ID to (library, normalized text); IDs keep their insertion
    order, which is also the tie-break order. Returns the candidates in that same order."""
    total = sum(weights.values())
    if total <= 0:
        raise ValueError("score weights must add up to more than 0")
    w = {k: v / total for k, v in weights.items()}
    ids = list(texts)
    longest = max((len(texts[i][1]) for i in ids), default=0)
    out: list[Candidate] = []
    for cid in ids:
        library, text = texts[cid]
        others = [texts[o][1] for o in ids if o != cid]
        parts = {
            "script_validity": script_validity(text),
            "completeness": completeness(text, longest),
            "agreement": agreement(text, others),
        }
        score = sum(w[name] * parts[name] for name in parts)
        out.append(Candidate(id=cid, library=library, text=text, score=score, components=parts))
    return out


def pick_winner(candidates: Sequence[Candidate]) -> Candidate | None:
    """The highest score. A tie goes to the earlier candidate (the order of config.json's extractors).
    None when there are no candidates with text."""
    best: Candidate | None = None
    for cand in candidates:
        if not cand.text:
            continue
        if best is None or cand.score > best.score:
            best = cand
    return best
