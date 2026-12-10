"""Runs one PDF book: every extractor reads every page, the candidates are scored, an optional LLM picks among
them, and one JSON file is written per page. Rules are in docs/reference/scoring.md.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from config import Settings
from core.events import LogContext
from core.exceptions import PdfError
from core.protocols import Extractor, LlmChooser, OcrEngine
from core.types import Candidate, LlmChoice, OcrPage, PageResult
from llm import choose_candidate
from output import write_manifest, write_page
from scoring.normalize import normalize
from scoring.score import pairwise_min_agreement, pick_winner, score_candidates
from utilities.files import safe_name

FLAG_NO_TEXT = "no_text_layer"
FLAG_OCR_DEFERRED = "ocr_deferred"
FLAG_DISAGREE = "extractors_disagree"
FLAG_OCR = "ocr"
FLAG_OCR_EMPTY = "ocr_no_text"


@dataclass
class BookSummary:
    book_id: str
    source_pdf: str
    pages: int = 0
    text_layer_pages: int = 0
    no_text_layer_pages: list[int] = field(default_factory=list)
    ocr_pages: int = 0
    no_text_pages: list[int] = field(default_factory=list)  # no text even after OCR (blank, or OCR off or failed)
    ocr_confidences: list[float] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    failed_extractors: list[str] = field(default_factory=list)
    llm_choices: int = 0
    llm_fallbacks: int = 0
    output_dir: Path = Path(".")

    @property
    def ok(self) -> bool:
        return not self.failed_pages


def book_id_for(pdf_path: Path) -> str:
    """The PDF's file name without its extension, with spaces as underscores: a folder name that's safe on Windows."""
    return re.sub(r"\s+", "_", safe_name(pdf_path.stem))


def page_ranges_text(pages: list[int]) -> str:
    """Sorted page numbers as compact ranges: [1, 2, 3, 7, 9, 10] -> "1-3, 7, 9-10"."""
    parts: list[str] = []
    start = prev = None
    for page in [*sorted(pages), None]:
        if start is not None and prev is not None and (page is None or page != prev + 1):
            parts.append(str(start) if start == prev else f"{start}-{prev}")
            start = None
        if page is not None and start is None:
            start = page
        prev = page
    return ", ".join(parts)


def text_chars(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def run_extractors(pdf_path: Path, extractors: list[Extractor], ctx: LogContext) -> tuple[dict[str, tuple[str, list[str]]], list[str]]:
    """Each extractor reads the whole PDF. Returns {id: (library, pages)} for those that worked, and the IDs
    that failed. A failure is logged and the book carries on with the others."""
    results: dict[str, tuple[str, list[str]]] = {}
    failed: list[str] = []
    for ext in extractors:
        started = time.perf_counter()
        try:
            pages = ext.extract_pages(pdf_path)
        except Exception as exc:
            # An expected PdfError is logged without a traceback; anything else is a bug, so it gets one.
            ctx.error("extract.fail", f"{ext.name} couldn't read the PDF", exc_info=not isinstance(exc, PdfError),
                      extractor=ext.name, error=f"{type(exc).__name__}: {exc}")
            failed.append(ext.name)
            continue
        ms = (time.perf_counter() - started) * 1000
        chars = sum(len(p) for p in pages)
        ctx.info("extract.pages", f"{ext.name} read the text layer", "success", duration_ms=ms,
                 extractor=ext.name, pages=len(pages), chars=chars)
        results[ext.name] = (ext.name, pages)
    return results, failed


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


# OCR progress is logged about this often (in pages), and at least every 20 pages.
_PROGRESS_STEPS = 20


def run_ocr(pdf_path: Path, pages: list[int], engine: OcrEngine, ctx: LogContext,
            on_page: Callable[[int, OcrPage], None]) -> set[int]:
    """OCR the pages without a text layer, handing each one to `on_page` as soon as it is read, so its file is
    written at once and progress is logged as the book goes. Returns the pages read. A failure is logged and
    leaves the rest of the pages deferred; the book carries on."""
    started = time.perf_counter()
    done: set[int] = set()
    every = max(1, min(20, len(pages) // _PROGRESS_STEPS))
    ctx.info("ocr.start", f"OCR of {len(pages)} page(s) without a text layer", engine=engine.name,
             languages=engine.languages, pages=len(pages))
    try:
        for page_no, read in engine.ocr_pages(pdf_path, pages):
            on_page(page_no, read)
            done.add(page_no)
            if len(done) % every == 0 or len(done) == len(pages):
                elapsed = time.perf_counter() - started
                eta = elapsed / len(done) * (len(pages) - len(done))
                ctx.info("ocr.progress", f"OCR {len(done)} of {len(pages)} pages ({elapsed:.0f}s, about {eta:.0f}s left)",
                         done=len(done), pages=len(pages))
    except Exception as exc:
        ctx.error("ocr.fail", f"OCR stopped on {pdf_path.name} after {len(done)} of {len(pages)} pages; "
                  "the rest stay without text", exc_info=not isinstance(exc, PdfError), engine=engine.name,
                  error=f"{type(exc).__name__}: {exc}")
        return done
    ms = (time.perf_counter() - started) * 1000
    ctx.info("ocr.pages", f"OCR read {len(done)} page(s) without a text layer", "success", duration_ms=ms,
             engine=engine.name, languages=engine.languages, pages=len(done))
    return done


def process_book(pdf_path: Path, settings: Settings, extractors: list[Extractor], chooser: LlmChooser | None,
                 ctx: LogContext, book_id: str | None = None, ocr: OcrEngine | None = None) -> BookSummary:
    """Process one PDF. Raises PdfError only when no extractor can read the file at all."""
    book = book_id or book_id_for(pdf_path)
    bctx = ctx.child(book_id=book)
    summary = BookSummary(book_id=book, source_pdf=pdf_path.name, output_dir=settings.output_dir)
    started = time.perf_counter()
    bctx.info("book.start", f"book {pdf_path.name}", source_pdf=str(pdf_path))

    texts, failed = run_extractors(pdf_path, extractors, bctx)
    summary.failed_extractors = failed
    if not texts:
        raise PdfError(f"no extractor could read {pdf_path.name}")

    page_count = max(len(pages) for _, pages in texts.values())
    if any(len(pages) != page_count for _, pages in texts.values()):
        bctx.warning("book.page_count", "extractors disagree on the page count; missing pages count as empty",
                     page_counts={cid: len(pages) for cid, (_, pages) in texts.items()})
    summary.pages = page_count

    # Decide every page from its text layer first, so the pages without one can be OCR'd together in parallel.
    results: dict[int, PageResult] = {}
    for index in range(page_count):
        page_no = index + 1
        pctx = bctx.child(page=page_no)
        raw: dict[str, tuple[str, str]] = {}
        for cid, (lib, pages) in texts.items():
            raw[cid] = (lib, pages[index] if index < len(pages) else "")
        try:
            results[page_no] = decide_page(book, pdf_path.name, page_no, raw, settings, chooser, pctx)
        except Exception as exc:
            pctx.error("page.fail", f"page {page_no} failed", exc_info=True, error=f"{type(exc).__name__}: {exc}")
            summary.failed_pages.append(page_no)

    def write(page_no: int, result: PageResult) -> None:
        pctx = bctx.child(page=page_no)
        try:
            path = write_page(settings.output_dir, result)
        except Exception as exc:
            pctx.error("page.fail", f"page {page_no} failed", exc_info=True, error=f"{type(exc).__name__}: {exc}")
            summary.failed_pages.append(page_no)
            return
        if result.method == "ocr" and result.winner is not None:
            summary.ocr_pages += 1
            summary.ocr_confidences.append(result.winner.score)
        elif result.winner is None:
            summary.no_text_pages.append(page_no)
            pctx.debug("page.no_text", "no text on this page", "fallback", flags=list(result.flags),
                       output=str(path))
        else:
            summary.text_layer_pages += 1
        if result.llm is not None:
            summary.llm_choices += 1 if result.llm.choice else 0
            summary.llm_fallbacks += 0 if result.llm.choice else 1
        pctx.debug("page.write", "page written", "success", output=str(path))

    # Pages that need no OCR are written first; OCR pages are written one by one as OCR finishes them.
    summary.no_text_layer_pages = [p for p, r in results.items() if r.winner is None]
    to_ocr = summary.no_text_layer_pages if ocr is not None else []
    for page_no, result in sorted(results.items()):
        if page_no not in to_ocr:
            write(page_no, result)
    if ocr is not None and to_ocr:
        engine = ocr
        done = run_ocr(pdf_path, to_ocr, engine, bctx,
                       lambda page_no, read: write(page_no, with_ocr(results[page_no], read, engine.name, settings)))
        for page_no in to_ocr:
            if page_no not in done:
                write(page_no, results[page_no])  # OCR stopped before this page: it stays deferred

    summary.failed_pages.sort()
    summary.no_text_pages.sort()
    if summary.no_text_pages:
        # One warning per book rather than one per page: a scanned book would otherwise print a line per page.
        why = "blank or unreadable even by OCR" if ocr is not None else "no text layer; OCR is off"
        bctx.warning("book.no_text", f"{len(summary.no_text_pages)} of {page_count} pages have no text ({why})",
                     "fallback", pages=page_ranges_text(summary.no_text_pages))
    ms = (time.perf_counter() - started) * 1000
    write_manifest(settings.output_dir, book, _manifest(summary, settings, ctx))
    bctx.info("book.done", f"book {pdf_path.name} done", "success" if summary.ok else "failure", duration_ms=ms,
              pages=summary.pages, text_layer_pages=summary.text_layer_pages,
              no_text_layer_pages=len(summary.no_text_layer_pages), ocr_pages=summary.ocr_pages,
              no_text_pages=len(summary.no_text_pages), failed_pages=len(summary.failed_pages),
              failed_extractors=failed, llm_choices=summary.llm_choices, llm_fallbacks=summary.llm_fallbacks)
    return summary


def _manifest(summary: BookSummary, settings: Settings, ctx: LogContext) -> dict[str, object]:
    return {
        "book_id": summary.book_id,
        "source_pdf": summary.source_pdf,
        "run_id": ctx.run_id,
        "written_at": datetime.now(timezone.utc).isoformat(),
        "pages": summary.pages,
        "text_layer_pages": summary.text_layer_pages,
        "no_text_layer_pages": summary.no_text_layer_pages,
        "ocr_pages": summary.ocr_pages,
        "no_text_pages": summary.no_text_pages,
        "failed_pages": summary.failed_pages,
        "failed_extractors": summary.failed_extractors,
        "extractors": list(settings.extractors),
        "scoring_weights": settings.scoring.weights,
        "ocr": {
            "enabled": settings.ocr.enabled,
            "engine": "tesseract" if settings.ocr.enabled else None,
            "languages": settings.ocr.languages if settings.ocr.enabled else None,
            "dpi": settings.ocr.dpi if settings.ocr.enabled else None,
            "mean_confidence": (round(sum(summary.ocr_confidences) / len(summary.ocr_confidences), 4)
                                if summary.ocr_confidences else None),
        },
        "llm": {
            "enabled": settings.llm.enabled,
            "provider": settings.llm.provider if settings.llm.enabled else None,
            "model": settings.llm.model if settings.llm.enabled else None,
            "choices": summary.llm_choices,
            "fallbacks": summary.llm_fallbacks,
        },
    }
