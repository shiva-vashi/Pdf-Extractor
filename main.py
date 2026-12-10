"""Command line for the PDF text extractor.

Usage:
    python main.py                               # every *.pdf in input_dir (config.local.json / config.json)
    python main.py book.pdf                      # one book, output in config.json's output_dir
    python main.py "D:\\Books" --out D:\\Out      # every *.pdf in a folder (not recursive)
    python main.py book.pdf --book-id gita-bhashya
    python main.py book.pdf --llm                # enable the LLM chooser for this run (Ollama)
    python main.py book.pdf --no-llm            # disable it, even when config.json enables it
    python main.py --help

Exit code: 0 every page of every book was written, 1 something failed (a book or a page), 2 bad usage or config.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path
from typing import Any

from config import Settings
from core.events import LogContext, configure_logging, new_run_id, shutdown_logging
from core.exceptions import ConfigError, PdfError
from extractors import build_extractors
from llm import build_chooser
from pipeline import BookSummary, process_book

OK, FAILED, USAGE = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract the text layer of PDF books, one JSON file per page.")
    parser.add_argument("paths", nargs="*", metavar="PATH",
                        help="A PDF file, or a folder of PDFs (default: input_dir in the config)")
    parser.add_argument("--out", metavar="DIR", help="Output folder (default: output_dir in config.json)")
    parser.add_argument("--log-dir", metavar="DIR", help="Log folder (default: log_dir in config.json)")
    parser.add_argument("--config", metavar="FILE", help="Config file to use instead of config.json")
    parser.add_argument("--book-id", metavar="ID", help="Book ID for a single PDF (default: the file name)")
    llm = parser.add_mutually_exclusive_group()
    llm.add_argument("--llm", action="store_true", help="Enable the LLM chooser for this run")
    llm.add_argument("--no-llm", action="store_true", help="Disable the LLM chooser for this run")
    parser.add_argument("-v", "--verbose", action="store_true", help="Debug messages on the console")
    parser.add_argument("-q", "--quiet", action="store_true", help="Console shows only warnings and errors")
    return parser


def collect_pdfs(paths: list[str]) -> list[Path]:
    """The PDFs named, and the *.pdf files in each folder named (sorted, not recursive)."""
    pdfs: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            pdfs.extend(sorted(p for p in path.glob("*.pdf") if p.is_file()))
        elif path.is_file():
            pdfs.append(path)
        else:
            raise PdfError(f"no such file or folder: {raw}")
    return pdfs


def input_paths(args: argparse.Namespace, settings: Settings) -> list[str]:
    """The paths named on the command line, or else the configured input_dir."""
    if args.paths:
        return list(args.paths)
    if settings.input_dir is None:
        raise PdfError("name a PDF or folder, or set input_dir in config.local.json")
    return [str(settings.input_dir)]


def apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    changes: dict[str, Any] = {}
    if args.out:
        changes["output_dir"] = Path(args.out).resolve()
    if args.log_dir:
        changes["log_dir"] = Path(args.log_dir).resolve()
    if args.llm or args.no_llm:
        changes["llm"] = dataclasses.replace(settings.llm, enabled=bool(args.llm))
    return dataclasses.replace(settings, **changes) if changes else settings


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        settings = apply_overrides(
            Settings.load(config_path=Path(args.config).resolve() if args.config else None), args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return USAGE

    run_id = new_run_id()
    configure_logging(settings.log_dir, run_id, verbose=args.verbose, quiet=args.quiet)
    ctx = LogContext(run_id)
    try:
        return run(args, settings, ctx)
    except Exception:
        ctx.error("run.crash", "the run crashed", exc_info=True)
        return FAILED
    finally:
        ctx.info("run.end", "run finished")
        shutdown_logging()


def run(args: argparse.Namespace, settings: Settings, ctx: LogContext) -> int:
    try:
        chooser = build_chooser(settings.llm)
        pdfs = collect_pdfs(input_paths(args, settings))
    except (ConfigError, PdfError) as exc:
        ctx.error("run.usage", str(exc))
        return USAGE
    if not pdfs:
        ctx.error("run.usage", "no PDF files to process")
        return USAGE
    if args.book_id and len(pdfs) != 1:
        ctx.error("run.usage", "--book-id needs exactly one PDF", pdfs=len(pdfs))
        return USAGE

    ctx.info("run.start", f"{len(pdfs)} PDF(s) to extract", output_dir=str(settings.output_dir),
             extractors=list(settings.extractors), llm_enabled=settings.llm.enabled)
    extractors = build_extractors(settings.extractors)
    if chooser is None:
        ctx.info("llm.disabled", "LLM chooser is off; the top score decides every page")

    exit_code = OK
    for pdf in pdfs:
        try:
            summary = process_book(pdf, settings, extractors, chooser, ctx,
                                book_id=args.book_id if len(pdfs) == 1 else None)
        except PdfError as exc:
            ctx.error("book.fail", str(exc), source_pdf=pdf.name)
            exit_code = FAILED
            continue
        except Exception:
            ctx.error("book.crash", f"{pdf.name} crashed", exc_info=True, source_pdf=pdf.name)
            exit_code = FAILED
            continue
        _report(summary)
        if not summary.ok:
            exit_code = FAILED
    return exit_code


def _report(summary: BookSummary) -> None:
    print(f"{summary.book_id}: {summary.pages} pages, {summary.text_layer_pages} with text, "
          f"{len(summary.no_text_layer_pages)} without text layer (OCR deferred), "
          f"{len(summary.failed_pages)} failed -> {summary.output_dir / summary.book_id}")


if __name__ == "__main__":
    sys.exit(main())
