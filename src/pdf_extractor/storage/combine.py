"""The book as one text file, rebuilt from its page files.

    <output_dir>/<book_id>/combined.txt

Each page's winning text (from pages/page-NNNN.json) follows a marker line, so any passage can be traced back to its page file:

    --- page 1 ---
    <text>

    --- page 2 (no text) ---

Pages listed in the manifest but without a page file (a page that failed to write) get `(missing)`, and a page file
that can't be read gets `(unreadable)`. The text is copied exactly; nothing is removed or rewritten.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.storage.layout import MANIFEST_FILE, PAGES_DIR
from pdf_extractor.utilities.files import read_json, write_text

COMBINED_FILE = "combined.txt"
_PAGE_FILE = re.compile(r"^page-(\d+)\.json$")


@dataclass
class Combined:
    path: Path
    pages: int = 0
    text_pages: int = 0
    no_text_pages: list[int] = field(default_factory=list)
    missing_pages: list[int] = field(default_factory=list)
    unreadable_pages: list[int] = field(default_factory=list)


def page_files(folder: Path) -> dict[int, Path]:
    """The page files of a book folder (in its pages/ folder), by page number."""
    found: dict[int, Path] = {}
    pages = folder / PAGES_DIR
    if not pages.is_dir():
        return found
    for path in pages.iterdir():
        match = _PAGE_FILE.match(path.name)
        if match and path.is_file():
            found[int(match.group(1))] = path
    return found


def _page_count(folder: Path, files: dict[int, Path]) -> int:
    """Pages in the book: the manifest's count, else the highest page file found."""
    try:
        manifest = read_json(folder / MANIFEST_FILE, default=None)
    except (OSError, ValueError):
        manifest = None
    pages = manifest.get("pages") if isinstance(manifest, dict) else None
    if isinstance(pages, int) and not isinstance(pages, bool) and pages >= 0:
        return max([pages, *files])
    return max(files, default=0)


def _winner_text(path: Path) -> str | None:
    """The page's winning text, None when the page has none. Raises ValueError when the file can't be used."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(str(exc)) from exc
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    winner = data.get("winner")
    if winner is None:
        return None
    text = winner.get("text") if isinstance(winner, dict) else None
    if not isinstance(text, str):
        raise ValueError("winner has no text")
    return text if text.strip() else None


def combine_book(folder: Path) -> Combined:
    """Write `folder`/combined.txt from the page files in `folder`. Raises PdfError when there are no pages."""
    if not folder.is_dir():
        raise PdfError(f"no extracted pages for this book: {folder} doesn't exist")
    files = page_files(folder)
    if not files:
        raise PdfError(f"no page files in {folder / PAGES_DIR}")
    result = Combined(path=folder / COMBINED_FILE, pages=_page_count(folder, files))
    parts: list[str] = []
    for page_no in range(1, result.pages + 1):
        path = files.get(page_no)
        if path is None:
            result.missing_pages.append(page_no)
            parts.append(f"--- page {page_no} (missing) ---\n")
            continue
        try:
            text = _winner_text(path)
        except ValueError:
            result.unreadable_pages.append(page_no)
            parts.append(f"--- page {page_no} (unreadable) ---\n")
            continue
        if text is None:
            result.no_text_pages.append(page_no)
            parts.append(f"--- page {page_no} (no text) ---\n")
        else:
            result.text_pages += 1
            parts.append(f"--- page {page_no} ---\n{text.rstrip()}\n")
    write_text(result.path, "\n".join(parts))
    return result
