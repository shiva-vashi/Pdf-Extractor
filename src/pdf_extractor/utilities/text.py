"""Text helpers with no project dependencies."""

from __future__ import annotations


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
    """Characters that aren't whitespace."""
    return sum(1 for ch in text if not ch.isspace())
