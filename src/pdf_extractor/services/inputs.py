"""Which PDFs a run reads: the paths named, or the configured input_dir, checked before anything is written."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pdf_extractor.config import Settings
from pdf_extractor.core.exceptions import UsageError
from pdf_extractor.storage.layout import book_id_for


def collect_pdfs(paths: Sequence[str]) -> list[Path]:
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
            raise UsageError(f"no such file or folder: {raw}")
    return pdfs


def input_paths(paths: Sequence[str], settings: Settings) -> list[str]:
    """The paths named on the command line, or else the configured input_dir."""
    if paths:
        return list(paths)
    if settings.input_dir is None:
        raise UsageError("name a PDF or folder, or set input_dir in config.local.json")
    return [str(settings.input_dir)]


def duplicate_book_ids(pdfs: list[Path]) -> dict[str, list[str]]:
    """Book IDs that two or more of `pdfs` would share, with their files. Compared case-insensitively, because
    the book folders would collide on Windows and macOS. Without this check the later book overwrites the earlier."""
    seen: dict[str, list[Path]] = {}
    for pdf in pdfs:
        seen.setdefault(book_id_for(pdf).casefold(), []).append(pdf)
    return {book_id_for(paths[0]): [str(p) for p in paths] for paths in seen.values() if len(paths) > 1}


def resolve_books(paths: Sequence[str], book_id: str | None, settings: Settings) -> list[Path]:
    """The PDFs to process. Raises UsageError when there are none, or they can't be processed as asked."""
    pdfs = collect_pdfs(input_paths(paths, settings))
    if not pdfs:
        raise UsageError("no PDF files to process")
    if book_id and len(pdfs) != 1:
        raise UsageError("--book-id needs exactly one PDF", pdfs=len(pdfs))
    clashes = duplicate_book_ids(pdfs) if not book_id else {}
    if clashes:
        listed = "; ".join(f"{book}: {', '.join(files)}" for book, files in clashes.items())
        raise UsageError(f"these PDFs would write to the same book folder, rename one of each: {listed}",
                         book_ids=clashes)
    return pdfs
