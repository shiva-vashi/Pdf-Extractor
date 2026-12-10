# Scoring and winner selection

> [Docs](../INDEX.md) › Reference › Scoring · Last updated: 2026-12-10

Every enabled extractor reads every page. The raw text is normalized, then each candidate is scored. Scores are
written to the page file, so every decision can be checked later.

## 1. Normalization

Applied to every candidate before scoring (`scoring/normalize.py`):

1. Unicode NFC.
2. Line endings become `\n`.
3. Control characters are removed, except tab and newline.
4. A word split across a line break with a hyphen is joined (`compu-\nter` becomes `computer`).
5. Runs of spaces collapse to one space. Lines are trimmed.
6. Runs of blank lines collapse to one blank line.

## 2. Components

Each component is between 0 and 1.

| Component | Definition |
|---|---|
| `script_validity` | Of the non-whitespace characters, the share that are ASCII, Latin-1 and Latin Extended (IAST diacritics), Devanagari (U+0900–097F and its extensions), or general punctuation. Replacement characters (U+FFFD), private-use characters and any other script count against it. Empty text scores 1. |
| `completeness` | The candidate's length divided by the longest candidate's length on the page, capped at 1. |
| `agreement` | The mean `difflib` similarity to each other candidate. With only one candidate it is 0. Identical texts score 1 without running `difflib`, and each pair is compared once per page; the conflict check reuses those values. `difflib` is quadratic in the text length, so this saves most of the run time on dense pages. |

## 3. Score

```text
score = w_script * script_validity + w_completeness * completeness + w_agreement * agreement
```

With the defaults, `w_script = 0.40`, `w_completeness = 0.30`, `w_agreement = 0.30`. The weights are normalized
to sum to 1, so the score stays between 0 and 1.

## 4. Winner

- A candidate with empty text never wins.
- The highest score wins. A tie goes to the earlier extractor in `extractors.enabled`.

## 5. Text layer check

If the winner has fewer non-whitespace characters than `min_text_chars`, the page has no text layer. It gets no
winner, the flags `no_text_layer` and `ocr_deferred`, and `method: no_text_layer`. When OCR is on, those pages
are then read by OCR ([OCR](../guides/ocr.md)): text that clears `min_text_chars` becomes the winner with
`method: ocr` and the flags `no_text_layer`, `ocr`; otherwise the page keeps no winner and gets `ocr_no_text`.
OCR text is normalized the same way but not scored against the extractors; its score is Tesseract's mean
confidence.

## 6. Conflict and the optional LLM

- A page is a **conflict** when the lowest pairwise similarity between non-empty candidates is below
  `scoring.conflict_threshold`. It is flagged `extractors_disagree`.
- The LLM is asked only when it is enabled, at least two candidates are non-empty, and either the page is a
  conflict or `llm.only_on_conflict` is false.
- The LLM receives the candidate IDs and texts, and must answer with one ID. The answer is accepted only if it
  names exactly one candidate. If the LLM fails, times out, answers with an unknown ID or crashes, the top score
  wins and `llm.fallback_reason` says why.
- An accepted LLM choice sets `method: llm`.

Limits: agreement only measures how much the extractors agree. Three extractors can agree on the same wrong
character. Scores are not calibrated against a hand-checked set yet; that is a later phase.
