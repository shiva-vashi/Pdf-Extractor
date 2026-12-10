"""Command-line arguments: the parser, the settings they override, and the RunRequest they make."""

from __future__ import annotations

import argparse
import dataclasses
from pathlib import Path
from typing import Any

from pdf_extractor.config import Settings
from pdf_extractor.tasks import RunRequest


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
    html = parser.add_mutually_exclusive_group()
    html.add_argument("--html", action="store_true",
                      help="Write <book>.html (set like the .docx; print it from a browser to make a PDF) for this run")
    html.add_argument("--no-html", action="store_true", help="Don't write the .html for this run")
    html.add_argument("--html-only", action="store_true",
                      help="Only rebuild the .html from the book's combined.txt (made first if missing); extract nothing")
    pdf = parser.add_mutually_exclusive_group()
    pdf.add_argument("--pdf", action="store_true",
                     help="Write <book>.pdf (the combined text, set like the .docx, with links and bookmarks) for this run")
    pdf.add_argument("--no-pdf", action="store_true", help="Don't write the .pdf for this run")
    pdf.add_argument("--pdf-only", action="store_true",
                     help="Only rebuild the .pdf from the book's combined.txt (made first if missing); extract nothing")
    parser.add_argument("-v", "--verbose", action="store_true", help="Debug messages on the console")
    parser.add_argument("-q", "--quiet", action="store_true", help="Console shows only warnings and errors")
    return parser


def load_settings(args: argparse.Namespace) -> Settings:
    """The config (or --config), with the command line's overrides. Raises ConfigError."""
    settings = Settings.load(config_path=Path(args.config).resolve() if args.config else None)
    return apply_overrides(settings, args)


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
    if args.html or args.no_html:
        changes["html"] = dataclasses.replace(settings.html, enabled=bool(args.html))
    if args.pdf or args.no_pdf:
        changes["pdf"] = dataclasses.replace(settings.pdf, enabled=bool(args.pdf))
    return dataclasses.replace(settings, **changes) if changes else settings


def to_request(args: argparse.Namespace) -> RunRequest:
    return RunRequest(paths=tuple(args.paths), book_id=args.book_id, combine_only=args.combine_only,
                      docx_only=args.docx_only, html_only=args.html_only,
                      pdf_only=args.pdf_only)
