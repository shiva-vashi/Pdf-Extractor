"""Decides one page: normalize and score the candidates, flag a conflict, optionally ask the LLM, or take the OCR
text for a page without a text layer. Rules are in docs/reference/scoring.md."""

from __future__ import annotations

from dataclasses import replace

from pdf_extractor.config import Settings
from pdf_extractor.core.events import LogContext
from pdf_extractor.core.protocols import LlmChooser
from pdf_extractor.core.types import Candidate, LlmChoice, OcrPage, PageResult
from pdf_extractor.llm import choose_candidate
from pdf_extractor.scoring.normalize import normalize
from pdf_extractor.scoring.score import pairwise_min_agreement, pick_winner, score_candidates
from pdf_extractor.utilities.text import text_chars

FLAG_NO_TEXT = "no_text_layer"
FLAG_OCR_DEFERRED = "ocr_deferred"
FLAG_DISAGREE = "extractors_disagree"
FLAG_OCR = "ocr"
FLAG_OCR_EMPTY = "ocr_no_text"


def decide_page(book_id: str, source_pdf: str, page: int, raw: dict[str, tuple[str, str]],
                settings: Settings, chooser: LlmChooser | None, ctx: LogContext) -> PageResult:
    """Scores one page's raw texts and decides the winner. `raw` maps extractor ID to (library, raw text)."""
    normalized = {cid: (lib, normalize(text)) for cid, (lib, text) in raw.items()}
    candidates = score_candidates(normalized, settings.scoring.weights)
    top = pick_winner(candidates)
    flags: list[str] = []

    if top is None or text_chars(top.text) < settings.min_text_chars:
        flags.extend([FLAG_NO_TEXT, FLAG_OCR_DEFERRED])
        return PageResult(book_id, source_pdf, page, tuple(candidates), None, "no_text_layer", False, None,
                          tuple(flags))

    conflict = pairwise_min_agreement([c.text for c in candidates]) < settings.scoring.conflict_threshold
    if conflict:
        flags.append(FLAG_DISAGREE)

    winner: Candidate = top
    method = "score"
    llm_choice: LlmChoice | None = None
    non_empty = [c for c in candidates if c.text]
    should_ask = chooser is not None and len(non_empty) >= 2 and (conflict or not settings.llm.only_on_conflict)
    if chooser is not None and should_ask:
        llm_choice = choose_candidate(chooser, non_empty, ctx)
        if llm_choice.choice is not None:
            winner = next(c for c in non_empty if c.id == llm_choice.choice)
            method = "llm"

    ctx.info("page.decided", f"page {page} decided", "success", page_method=method, winner=winner.id,
             score=round(winner.score, 4), conflict=conflict)
    return PageResult(book_id, source_pdf, page, tuple(candidates), winner, method, conflict, llm_choice,
                      tuple(flags))


def with_ocr(result: PageResult, read: OcrPage, engine: str, settings: Settings) -> PageResult:
    """The page with its OCR text as the winner, or still without text when OCR found too little."""
    text = normalize(read.text)
    if text_chars(text) < settings.min_text_chars:
        return replace(result, flags=(FLAG_NO_TEXT, FLAG_OCR_EMPTY))
    cand = Candidate(id=engine, library=engine, text=text, score=read.confidence,
                     components={"ocr_confidence": read.confidence})
    return replace(result, candidates=(*result.candidates, cand), winner=cand, method="ocr",
                   flags=(FLAG_NO_TEXT, FLAG_OCR))
