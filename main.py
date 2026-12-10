"""Command line for the PDF text extractor.

Usage:
    python main.py                               # every *.pdf in input_dir (config.local.json / config.json)
    python main.py book.pdf                      # one book, output in config.json's output_dir
    python main.py "D:\\Books" --out D:\\Out      # every *.pdf in a folder (not recursive)
    python main.py book.pdf --book-id gita-bhashya
    python main.py book.pdf --llm                # enable the LLM chooser for this run (Ollama)
    python main.py book.pdf --no-llm            # disable it, even when config.json enables it
    python main.py book.pdf --combine            # also write <book>/combined.txt at the end of the book
    python main.py --combine-only                # only rebuild combined.txt from existing page files (no OCR)
    python main.py book.pdf --docx               # also write <book>/<book>.docx, editable, from combined.txt
    python main.py --docx-only                   # only rebuild the .docx from the existing combined.txt
    python main.py book.pdf --pdf                # also write <book>/<book>.pdf, set like the .docx, from combined.txt
    python main.py --pdf-only                    # only rebuild the .pdf from the existing combined.txt
    python main.py --help                        # Show this help message and exit

Exit code: 0 every page of every book was written, 1 something failed (a book or a page), 2 bad usage or config.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
import time
from pathlib import Path
from typing import Any

from book_style import pdf_page_sizes
from combine import COMBINED_FILE, combine_book
from config import Settings
from core.events import LogContext, configure_logging, new_run_id, shutdown_logging
from core.exceptions import ConfigError, PdfError
from extractors import build_extractors
from llm import build_chooser
from ocr import build_ocr
from docx_book import write_docx
from pdf_book import write_pdf
from pipeline import BookSummary, book_id_for, page_ranges_text, process_book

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
    combine = parser.add_mutually_exclusive_group()
    combine.add_argument("--combine", action="store_true",
                         help="Write combined.txt (the whole book, with page markers) for this run")
    combine.add_argument("--no-combine", action="store_true", help="Don't write combined.txt for this run")
    combine.add_argument("--combine-only", action="store_true",
                         help="Only rebuild combined.txt from the page files already written; extract nothing")
    docx = parser.add_mutually_exclusive_group()
    docx.add_argument("--docx", action="store_true",
                      help="Write <book>.docx (the combined text, page per page, editable) for this run")
    docx.add_argument("--no-docx", action="store_true", help="Don't write the .docx for this run")
    docx.add_argument("--docx-only", action="store_true",
                      help="Only rebuild the .docx from the book's combined.txt (made first if missing); extract nothing")
    pdf = parser.add_mutually_exclusive_group()
    pdf.add_argument("--pdf", action="store_true",
                     help="Write <book>.pdf (the combined text, set like the .docx, with links and bookmarks) for this run")
    pdf.add_argument("--no-pdf", action="store_true", help="Don't write the .pdf for this run")
    pdf.add_argument("--pdf-only", action="store_true",
                     help="Only rebuild the .pdf from the book's combined.txt (made first if missing); extract nothing")
    parser.add_argument("-v", "--verbose", action="store_true", help="Debug messages on the console")
    parser.add_argument("-q", "--quiet", action="store_true", help="Console shows only warnings and errors")
    return parser


def collect_pdfs(paths: list[str]) -> list[Path]:
    """The PDFs named, and the *.pdf files in each folder named (sorted, not recursive)."""
    pdfs: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            # Match the extension and sort by name case-insensitively, so every OS finds the same files in the same
            # order (glob and Path ordering are case-sensitive on Linux and macOS, case-insensitive on Windows).
            found = (p for p in path.iterdir() if p.suffix.lower() == ".pdf" and p.is_file())
            pdfs.extend(sorted(found, key=lambda p: (p.name.casefold(), p.name)))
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


def duplicate_book_ids(pdfs: list[Path]) -> dict[str, list[str]]:
    """Book IDs that two or more of `pdfs` would share, with their files. Compared case-insensitively, because
    the book folders would collide on Windows and macOS. Without this check the later book overwrites the earlier."""
    seen: dict[str, list[Path]] = {}
    for pdf in pdfs:
        seen.setdefault(book_id_for(pdf).casefold(), []).append(pdf)
    return {book_id_for(paths[0]): [str(p) for p in paths] for paths in seen.values() if len(paths) > 1}


def use_utf8_console() -> None:
    """Write the console as UTF-8. When stdout or stderr is redirected (Task Scheduler, `> file`), Windows
    Python uses the ANSI code page, and printing a Devanagari book name would raise UnicodeEncodeError."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")


def apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    changes: dict[str, Any] = {}
    if args.out:
        changes["output_dir"] = Path(args.out).resolve()
    if args.log_dir:
        changes["log_dir"] = Path(args.log_dir).resolve()
    if args.llm or args.no_llm:
        changes["llm"] = dataclasses.replace(settings.llm, enabled=bool(args.llm))
    if args.combine or args.no_combine:
        changes["combine"] = dataclasses.replace(settings.combine, enabled=bool(args.combine))
    if args.docx or args.no_docx:
        changes["docx"] = dataclasses.replace(settings.docx, enabled=bool(args.docx))
    if args.pdf or args.no_pdf:
        changes["pdf"] = dataclasses.replace(settings.pdf, enabled=bool(args.pdf))
    return dataclasses.replace(settings, **changes) if changes else settings


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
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
    clashes = duplicate_book_ids(pdfs) if not args.book_id else {}
    if clashes:
        listed = "; ".join(f"{book}: {', '.join(files)}" for book, files in clashes.items())
        ctx.error("run.usage", f"these PDFs would write to the same book folder, rename one of each: {listed}",
                  book_ids=clashes)
        return USAGE

    if args.combine_only or args.docx_only or args.pdf_only:
        return rebuild_only(pdfs, args, settings, ctx)

    ctx.info("run.start", f"{len(pdfs)} PDF(s) to extract", output_dir=str(settings.output_dir),
             extractors=list(settings.extractors), llm_enabled=settings.llm.enabled)
    extractors = build_extractors(settings.extractors, settings.workers)
    ocr = build_ocr(settings.ocr, settings.workers)
    if chooser is None:
        ctx.info("llm.disabled", "LLM chooser is off; the top score decides every page")

    exit_code = OK
    for pdf in pdfs:
        try:
            summary = process_book(pdf, settings, extractors, chooser, ctx,
                                book_id=args.book_id if len(pdfs) == 1 else None, ocr=ocr)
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
        folder = summary.output_dir / summary.book_id
        # The Word file and the PDF are built from combined.txt, so turning either on writes the combined text too.
        combined = settings.combine.enabled or settings.docx.enabled or settings.pdf.enabled
        if combined and not combine(folder, summary.book_id, ctx):
            exit_code = FAILED
            continue
        if settings.docx.enabled and not make_docx(pdf, folder, summary.book_id, ctx):
            exit_code = FAILED
        if settings.pdf.enabled and not make_pdf(pdf, folder, summary.book_id, settings, ctx):
            exit_code = FAILED
    return exit_code


def combine(folder: Path, book_id: str, ctx: LogContext) -> bool:
    """Write the book's combined.txt and report it. False (logged) when it couldn't be written."""
    bctx = ctx.child(book_id=book_id)
    try:
        result = combine_book(folder)
    except (PdfError, OSError) as exc:
        bctx.error("combine.fail", f"couldn't write the combined text: {exc}", error=f"{type(exc).__name__}: {exc}")
        return False
    gaps = len(result.no_text_pages) + len(result.missing_pages) + len(result.unreadable_pages)
    bctx.info("combine.done", f"combined text of {result.pages} pages written", "success", output=str(result.path),
              pages=result.pages, text_pages=result.text_pages, no_text_pages=len(result.no_text_pages),
              missing_pages=len(result.missing_pages), unreadable_pages=len(result.unreadable_pages))
    if result.missing_pages or result.unreadable_pages:
        bctx.warning("combine.gaps", "pages without a usable page file are marked in the combined text",
                     "fallback", missing=page_ranges_text(result.missing_pages),
                     unreadable=page_ranges_text(result.unreadable_pages))
    print(f"{book_id}: combined text, {result.text_pages} of {result.pages} pages with text"
          f"{f', {gaps} marked without' if gaps else ''} -> {result.path}")
    return True


def make_docx(pdf: Path, folder: Path, book_id: str, ctx: LogContext) -> bool:
    """Write the book's .docx from its combined.txt and report it. False (logged) when it couldn't be written."""
    bctx = ctx.child(book_id=book_id)
    started = time.perf_counter()
    try:
        result = write_docx(folder, book_id, pdf_page_sizes(pdf))
    except PdfError as exc:
        bctx.error("docx.fail", str(exc), error=str(exc))
        return False
    size_mb = result.path.stat().st_size / 2**20
    bctx.info("docx.done", f"Word file of {result.pages} pages written", "success",
              duration_ms=(time.perf_counter() - started) * 1000, output=str(result.path), pages=result.pages,
              text_pages=result.text_pages, size_mb=round(size_mb, 1),
              font_size=result.font_size, smaller_text_pages=page_ranges_text(result.shrunk_pages))
    smaller = f", {len(result.shrunk_pages)} set smaller to fit" if result.shrunk_pages else ""
    print(f"{book_id}: Word file, {result.pages} pages, {result.text_pages} with text, {result.font_size:g} pt"
          f"{smaller} -> {result.path}")
    return True


def make_pdf(pdf: Path, folder: Path, book_id: str, settings: Settings, ctx: LogContext) -> bool:
    """Write the book's .pdf from its combined.txt and report it. False (logged) when it couldn't be written."""
    bctx = ctx.child(book_id=book_id)
    started = time.perf_counter()
    try:
        result = write_pdf(folder, book_id, pdf_page_sizes(pdf), settings.pdf.fonts_dir)
    except PdfError as exc:
        bctx.error("pdf.fail", str(exc), error=str(exc))
        return False
    size_mb = result.path.stat().st_size / 2**20
    bctx.info("pdf.done", f"PDF of {result.pages} pages written", "success",
              duration_ms=(time.perf_counter() - started) * 1000, output=str(result.path), pages=result.pages,
              size_mb=round(size_mb, 1), font_size=result.font_size,
              smaller_text_pages=page_ranges_text(result.shrunk_pages), links=result.links,
              bookmarks=result.bookmarks)
    smaller = f", {len(result.shrunk_pages)} set smaller to fit" if result.shrunk_pages else ""
    print(f"{book_id}: PDF, {result.pages} pages, {result.font_size:g} pt{smaller}, {result.links} contents links, "
          f"{result.bookmarks} bookmarks -> {result.path}")
    return True


def rebuild_only(pdfs: list[Path], args: argparse.Namespace, settings: Settings, ctx: LogContext) -> int:
    """Rebuild combined.txt, the .docx and/or the .pdf for each book from the page files of an earlier run,
    without extracting anything."""
    what = " and ".join(name for name, on in (("combined text", args.combine_only), ("Word file", args.docx_only),
                                              ("PDF", args.pdf_only)) if on)
    ctx.info("run.start", f"{len(pdfs)} book(s): rebuilding the {what} from existing page files",
             output_dir=str(settings.output_dir))
    exit_code = OK
    for pdf in pdfs:
        book_id = args.book_id if args.book_id else book_id_for(pdf)
        folder = settings.output_dir / book_id
        # --docx-only and --pdf-only keep an existing combined.txt, so edits made to it carry into them
        needs_combined = args.combine_only or not (folder / COMBINED_FILE).is_file()
        if needs_combined and not combine(folder, book_id, ctx):
            exit_code = FAILED
            continue
        if args.docx_only and not make_docx(pdf, folder, book_id, ctx):
            exit_code = FAILED
        if args.pdf_only and not make_pdf(pdf, folder, book_id, settings, ctx):
            exit_code = FAILED
    return exit_code


def _report(summary: BookSummary) -> None:
    print(f"{summary.book_id}: {summary.pages} pages, {summary.text_layer_pages} from the text layer, "
          f"{summary.ocr_pages} by OCR, {len(summary.no_text_pages)} without text, "
          f"{len(summary.failed_pages)} failed -> {summary.output_dir / summary.book_id}")


if __name__ == "__main__":
    sys.exit(main())
