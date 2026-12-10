"""Where the results go: one JSON file per page, and a manifest per book.

    <output_dir>/<book_id>/pages/page-0001.json
    <output_dir>/<book_id>/manifest.json

The format is documented in docs/reference/output-format.md.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pdf_extractor.core.types import PageResult
from pdf_extractor.utilities.files import safe_name, write_json

MANIFEST_FILE = "manifest.json"
PAGES_DIR = "pages"  # the page files get their own folder, so the book folder holds only the whole-book files


def book_id_for(pdf_path: Path) -> str:
    """The PDF's file name without its extension, with spaces as underscores: a folder name that's safe on Windows."""
    return re.sub(r"\s+", "_", safe_name(pdf_path.stem))


def book_dir(output_dir: Path, book_id: str) -> Path:
    return output_dir / book_id


def page_path(output_dir: Path, book_id: str, page: int) -> Path:
    return book_dir(output_dir, book_id) / PAGES_DIR / f"page-{page:04d}.json"


def write_page(output_dir: Path, result: PageResult) -> Path:
    path = page_path(output_dir, result.book_id, result.page)
    write_json(path, result.to_dict())
    return path


def write_manifest(output_dir: Path, book_id: str, data: dict[str, Any]) -> Path:
    path = book_dir(output_dir, book_id) / MANIFEST_FILE
    write_json(path, data)
    return path
