"""The tasks a run can do, and the one place their dependencies are built.

    ExtractBooksTask    extract each book's pages, then write the whole-book outputs that are on
    RebuildOutputsTask  --combine-only / --docx-only / --html-only: rebuild outputs from an earlier run's files

main.py turns the command line into a RunRequest and calls run_task(); everything after that happens here.

TASKS declares the same tasks for ActionHub, the shared task portal: the arguments that select each one and every
input it reads. task-manifest.json is generated from it (`python main.py --write-task-manifest`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pdf_extractor.config import Settings
from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import ConfigError, PdfError, UsageError
from pdf_extractor.core.protocols import Extractor, LlmChooser, OcrEngine
from pdf_extractor.extractors import build_extractors
from pdf_extractor.llm import build_chooser
from pdf_extractor.ocr import build_ocr
from pdf_extractor.pipeline import process_book
from pdf_extractor.publishing.book_style import pdf_page_sizes
from pdf_extractor.publishing.docx_book import write_docx
from pdf_extractor.publishing.html_book import write_html
from pdf_extractor.services.book_outputs import (Book, BookOutput, CombinedTextOutput, HtmlFileOutput, WordFileOutput,
                                                 write_outputs)
from pdf_extractor.services.exit_codes import ExitCode
from pdf_extractor.services.inputs import resolve_books
from pdf_extractor.services.reporting import Reporter
from pdf_extractor.storage.layout import book_dir, book_id_for


@dataclass(frozen=True)
class RunRequest:
    """What the command line asked for, free of argparse."""

    paths: tuple[str, ...] = ()
    book_id: str | None = None
    combine_only: bool = False
    docx_only: bool = False
    html_only: bool = False

    @property
    def rebuild_only(self) -> bool:
        return self.combine_only or self.docx_only or self.html_only

    @property
    def task_name(self) -> str:
        """The TASKS entry this request runs. --html-only and --docx-only may add --combine-only, which then only
        rebuilds combined.txt first."""
        if self.html_only:
            return "rebuild-html"
        if self.docx_only:
            return "rebuild-docx"
        if self.combine_only:
            return "rebuild-combined"
        return "extract"


@dataclass(frozen=True)
class TaskInput:
    """One input of a task, as ActionHub's form shows it and puts it on the command line.

    `flag` None means the task's argv places it with a {name?} placeholder (the PATH positional). `kind` is the
    contract's x-cli kind: "value" (the flag, then the value) or "switch" (the flag alone, when true). `default`
    None means the config decides; the description says which key.
    """

    name: str
    type: str
    description: str
    flag: str | None = None
    kind: str = "value"
    default: bool | None = None

    @property
    def dest(self) -> str:
        """The argparse attribute the input arrives in."""
        return self.flag.lstrip("-").replace("-", "_") if self.flag else "paths"


@dataclass(frozen=True)
class TaskSpec:
    """One task ActionHub can run: its name, the arguments that select it, and its inputs."""

    name: str
    description: str
    category: str
    argv: tuple[str, ...]
    inputs: tuple[TaskInput, ...]
    rules: tuple[str, ...] = ()
    # Every task writes into the same output folder, and OCR uses every worker: ActionHub runs one at a time.
    exclusive: bool = True


_BOOK_INPUTS = (
    TaskInput("path", "string", "A PDF file, or a folder of PDFs (not recursive). Default: input_dir in the config"),
    TaskInput("book_id", "string", "Book folder name, for exactly one PDF. Default: the file name, spaces as _",
              "--book-id"),
    TaskInput("out", "string", "Output folder. Default: output_dir in the config", "--out"),
    TaskInput("log_dir", "string", "Log folder. Default: log_dir in the config", "--log-dir"),
    TaskInput("config", "string", "Config file to use instead of config.json; config.local.json is still read",
              "--config"),
)
_BOOK_ID_RULE = "book_id needs path to name exactly one PDF."


def _switch(name: str, description: str) -> TaskInput:
    return TaskInput(name, "boolean", description, "--" + name.replace("_", "-"), "switch", False)


def _rebuild_combined_first() -> TaskInput:
    return TaskInput("rebuild_combined", "boolean", "Rebuild combined.txt from the page files first",
                     "--combine-only", "switch", False)


TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        "extract",
        "Extract each book's text layer (and OCR the pages without one), one JSON file per page, then write the "
        "whole-book outputs that are on",
        "extraction", ("{path?}",),
        _BOOK_INPUTS + (
            _switch("llm", "Turn the LLM chooser on for this run. Default: llm.enabled in the config"),
            _switch("no_llm", "Turn the LLM chooser off for this run"),
            _switch("combine", "Write combined.txt for this run. Default: combine.enabled in the config"),
            _switch("no_combine", "Don't write combined.txt for this run"),
            _switch("docx", "Write <book>.docx for this run. Default: docx.enabled in the config"),
            _switch("no_docx", "Don't write the .docx for this run"),
            _switch("html", "Write <book>.html for this run. Default: html.enabled in the config"),
            _switch("no_html", "Don't write the .html for this run"),
        ),
        rules=("Set at most one of llm and no_llm, of combine and no_combine, of docx and no_docx, and of html "
               "and no_html.", _BOOK_ID_RULE),
    ),
    TaskSpec("rebuild-combined", "Rebuild each book's combined.txt from the page files an earlier run wrote; "
             "extract nothing", "outputs", ("--combine-only", "{path?}"), _BOOK_INPUTS, rules=(_BOOK_ID_RULE,)),
    TaskSpec("rebuild-docx", "Rebuild each book's .docx from its combined.txt (made first if missing), keeping "
             "edits made to it; extract nothing", "outputs", ("--docx-only", "{path?}"),
             _BOOK_INPUTS + (_rebuild_combined_first(),), rules=(_BOOK_ID_RULE,)),
    TaskSpec("rebuild-html", "Rebuild each book's .html from its combined.txt (made first if missing), keeping "
             "edits made to it; extract nothing", "outputs", ("--html-only", "{path?}"),
             _BOOK_INPUTS + (_rebuild_combined_first(),), rules=(_BOOK_ID_RULE,)),
)


class Task(Protocol):
    def run(self, pdfs: list[Path]) -> ExitCode: ...


class ExtractBooksTask:
    """Extract every book, then write its whole-book outputs. A failed book fails the run; the rest still run."""

    def __init__(self, settings: Settings, ctx: LogContext, extractors: list[Extractor], chooser: LlmChooser | None,
                 ocr: OcrEngine | None, outputs: Sequence[BookOutput], reporter: Reporter,
                 book_id: str | None = None) -> None:
        self._settings = settings
        self._ctx = ctx
        self._extractors = extractors
        self._chooser = chooser
        self._ocr = ocr
        self._outputs = outputs
        self._reporter = reporter
        self._book_id = book_id

    def run(self, pdfs: list[Path]) -> ExitCode:
        settings, ctx = self._settings, self._ctx
        ctx.info("run.start", f"{len(pdfs)} PDF(s) to extract", books=len(pdfs), output_dir=str(settings.output_dir),
                 extractors=list(settings.extractors), llm_enabled=settings.llm.enabled)
        if self._chooser is None:
            ctx.info("llm.disabled", "LLM chooser is off; the top score decides every page")
        book_id = self._book_id if len(pdfs) == 1 else None
        exit_code = ExitCode.OK
        for pdf in pdfs:
            ok = self._run_book(pdf, book_id)
            book_finished(self._ctx, book_id or book_id_for(pdf), pdf, ok)
            if not ok:
                exit_code = ExitCode.FAILED
        return exit_code

    def _run_book(self, pdf: Path, book_id: str | None) -> bool:
        try:
            summary = process_book(pdf, self._settings, self._extractors, self._chooser, self._ctx,
                                   book_id=book_id, ocr=self._ocr)
        except PdfError as exc:
            self._ctx.error("book.fail", str(exc), source_pdf=pdf.name)
            return False
        except Exception:
            self._ctx.error("book.crash", f"{pdf.name} crashed", exc_info=True, source_pdf=pdf.name)
            return False
        self._reporter.book_extracted(summary)
        outputs_ok = write_outputs(Book(pdf, summary.book_id, summary.folder), self._outputs)
        return summary.ok and outputs_ok


class RebuildOutputsTask:
    """Rebuild combined.txt, the .docx and/or the .html of each book from an earlier run's files; extract nothing."""

    def __init__(self, settings: Settings, ctx: LogContext, outputs: Sequence[BookOutput], what: str,
                 book_id: str | None = None) -> None:
        self._settings = settings
        self._ctx = ctx
        self._outputs = outputs
        self._what = what
        self._book_id = book_id

    def run(self, pdfs: list[Path]) -> ExitCode:
        self._ctx.info("run.start", f"{len(pdfs)} book(s): rebuilding the {self._what} from existing page files",
                       books=len(pdfs), output_dir=str(self._settings.output_dir))
        exit_code = ExitCode.OK
        for pdf in pdfs:
            book_id = self._book_id or book_id_for(pdf)
            ok = write_outputs(Book(pdf, book_id, book_dir(self._settings.output_dir, book_id)), self._outputs)
            book_finished(self._ctx, book_id, pdf, ok)
            if not ok:
                exit_code = ExitCode.FAILED
        return exit_code


def book_finished(ctx: LogContext, book_id: str, pdf: Path, ok: bool) -> None:
    """`book.finish`: one book is over, its whole-book outputs included. ActionHub's item.finished comes from it."""
    ctx.child(book_id=book_id).info("book.finish", f"book {pdf.name} finished", "success" if ok else "failure",
                                    source_pdf=pdf.name)


def extraction_outputs(settings: Settings, ctx: LogContext, reporter: Reporter) -> list[BookOutput]:
    """The outputs on in the settings. The Word file and the HTML are built from combined.txt, so turning either on
    writes the combined text too."""
    outputs: list[BookOutput] = []
    if settings.combine.enabled or settings.docx.enabled or settings.html.enabled:
        outputs.append(CombinedTextOutput(ctx, reporter))
    if settings.docx.enabled:
        outputs.append(WordFileOutput(ctx, reporter, write_docx, pdf_page_sizes))
    if settings.html.enabled:
        outputs.append(HtmlFileOutput(ctx, reporter, write_html, pdf_page_sizes))
    return outputs


def rebuild_outputs(request: RunRequest, settings: Settings, ctx: LogContext,
                    reporter: Reporter) -> list[BookOutput]:
    """--docx-only and --html-only keep an existing combined.txt, so edits made to it carry into them."""
    outputs: list[BookOutput] = [CombinedTextOutput(ctx, reporter, rebuild=request.combine_only)]
    if request.docx_only:
        outputs.append(WordFileOutput(ctx, reporter, write_docx, pdf_page_sizes))
    if request.html_only:
        outputs.append(HtmlFileOutput(ctx, reporter, write_html, pdf_page_sizes))
    return outputs


def create_task(request: RunRequest, settings: Settings, ctx: LogContext, reporter: Reporter,
                chooser: LlmChooser | None) -> Task:
    if request.rebuild_only:
        what = " and ".join(name for name, on in (("combined text", request.combine_only),
                                                  ("Word file", request.docx_only), ("HTML", request.html_only)) if on)
        return RebuildOutputsTask(settings, ctx, rebuild_outputs(request, settings, ctx, reporter), what,
                                  request.book_id)
    return ExtractBooksTask(settings, ctx, build_extractors(settings.extractors, settings.workers), chooser,
                            build_ocr(settings.ocr, settings.workers, ctx), extraction_outputs(settings, ctx, reporter),
                            reporter, request.book_id)


def run_task(request: RunRequest, settings: Settings, ctx: LogContext, reporter: Reporter) -> ExitCode:
    """Check the request, then run the task it asks for. Usage problems are logged and return USAGE."""
    try:
        chooser = build_chooser(settings.llm)
        pdfs = resolve_books(request.paths, request.book_id, settings)
    except UsageError as exc:
        ctx.error("run.usage", str(exc), **exc.fields)
        return ExitCode.USAGE
    except ConfigError as exc:
        ctx.error("run.usage", str(exc))
        return ExitCode.USAGE
    return create_task(request, settings, ctx, reporter, chooser).run(pdfs)
