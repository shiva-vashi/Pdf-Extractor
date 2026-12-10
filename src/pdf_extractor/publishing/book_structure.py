"""A book's printed structure, read from its combined text: the contents pages, the chapter headings they point to,
running headers and page numbers. The Word file uses it to style the book and to link the contents to its chapters.

Nothing here is specific to one book. The contents pages are the page that says "Contents" near its top and the
pages after it that are mostly entries ("3. Unique Graces in Life 3 8"). An entry's printed page number becomes a
PDF page through the page numbers printed at the foot of the pages; its heading is the line near the top of that
page (or one page either side) that reads like the entry's title. A book without a contents page gets running
headers, page numbers and verses styled, and no headings or links.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pdf_extractor.storage.combine import COMBINED_FILE
from pdf_extractor.core.exceptions import PdfError

# Paragraph kinds
BODY = "body"
VERSE = "verse"  # Devanagari verse, centred
TITLE = "title"  # the "Contents" title
HEADING = "heading"  # a chapter heading: Word's Heading 1
SUBHEADING = "subheading"  # a sub-entry's heading, such as "(a) Annamaya kośa": Word's Heading 2
SUBTITLE = "subtitle"  # the verse range under a heading, such as "(117-119)"
ENTRY = "entry"  # a contents entry, linked to its heading
RUNNING = "running"  # the running header at the top of a page
FOLIO = "folio"  # the page number at the foot of a page


TOP_LINES = 4  # a heading is among a page's first lines
MATCH_RATIO = 0.8  # how closely a heading must read like its contents entry (letters only, accents ignored)
SEARCH_PAGES = 40  # how far past the last heading to look for an entry whose page number can't be placed
_ROMAN = re.compile(r"[ivxlc]{1,7}")
_FOLIO = re.compile(r"\d{1,4}|[ivxlc]{1,7}")
_ENTRY = re.compile(r"^(?P<text>.*?[^\W\d_].*?)[\s.·…]+(?P<page>\d{1,4}|[ivxlc]{1,7})$")
_LABEL = re.compile(r"^\s*(?:\((?P<a>\w{1,3})\)|(?P<b>\w{1,3})[.)])\s*")
_NUMBERED = re.compile(r"^\s*(?:\(\w{1,3}\)|\d{1,3}[.)]|[a-z][.)])\s*\S")
_VERSES = re.compile(r"^\(\s*\d+\s*(?:[-–]\s*\d+)?\s*\)$")
_DEVANAGARI = re.compile("[ऀ-ॿ]")
_MARKER = re.compile(r"^--- page (\d+)(?: \((?:no text|missing|unreadable)\))? ---$")


@dataclass(frozen=True)
class Para:
    """One Word paragraph: lines joined with line breaks."""

    text: str
    kind: str = BODY
    anchor: str | None = None  # a bookmark on this paragraph
    link: str | None = None  # the bookmark this paragraph links to (contents entries)
    page_ref: str = ""  # a contents entry's printed page number, set right-aligned after a dotted leader


@dataclass
class _Entry:
    page: int  # the contents page it's on
    line: int
    text: str  # the line without its page number
    title: str  # letters only, for matching
    label: str  # "40", "a" or ""
    printed: str  # its printed page number, "" when it has none
    target: int | None = None  # the PDF page it points to


def norm(text: str) -> str:
    """Lower-case ASCII letters only: accents, digits, punctuation and Devanagari dropped."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if "a" <= c <= "z")


def label_of(line: str) -> str:
    match = _LABEL.match(line)
    return (match.group("a") or match.group("b")).lower() if match else ""


def split_pages(combined: str) -> dict[int, str]:
    """combined.txt's text by page number. Text before the first marker is ignored; a page without text is ""."""
    pages: dict[int, list[str]] = {}
    current: list[str] | None = None
    for line in combined.splitlines():
        match = _MARKER.match(line)
        if match:
            current = pages.setdefault(int(match.group(1)), [])
        elif current is not None:
            current.append(line)
    return {page: "\n".join(lines).strip("\n") for page, lines in pages.items()}


def read_pages(folder: Path) -> dict[int, str]:
    """The book's pages from `folder`/combined.txt. Raises PdfError when it's missing or has no page markers."""
    source = folder / COMBINED_FILE
    if not source.is_file():
        raise PdfError(f"no combined text to build from: {source} doesn't exist")
    pages = split_pages(source.read_text(encoding="utf-8"))
    if not pages:
        raise PdfError(f"{source} has no '--- page N ---' markers")
    return pages


def blocks_of(text: str) -> list[str]:
    """A page's paragraphs: blocks of lines separated by blank lines. A page without text is one empty block."""
    return [block.strip("\n") for block in re.split(r"\n\s*\n", text) if block.strip()] or [""]


def lay_out(pages: dict[int, str]) -> dict[int, list[Para]]:
    """Each page's paragraphs, with the book's structure marked on them."""
    lines = {n: text.split("\n") for n, text in pages.items()}
    filled = {n: [i for i, line in enumerate(page) if line.strip()] for n, page in lines.items()}
    roles: dict[int, dict[int, Para]] = {n: {} for n in pages}

    folios = _folios(lines, filled, roles)
    contents = _contents_pages(lines, filled)
    entries = _entries(lines, filled, contents)
    _place(entries, folios, contents, pages)
    anchors = _headings(entries, lines, filled, roles, contents)
    for entry in entries:
        link = anchors.get(id(entry))
        roles[entry.page][entry.line] = Para(entry.text, ENTRY, link=link, page_ref=entry.printed)
    for n in contents:
        for i in filled[n][:3]:
            if norm(lines[n][i]) in ("contents", "tableofcontents"):
                roles[n][i] = Para(lines[n][i].strip(), TITLE)
    _running_headers(lines, filled, roles, contents, entries)
    return {n: _paras(lines[n], roles[n]) for n in sorted(pages)}


def _folios(lines: dict[int, list[str]], filled: dict[int, list[int]],
            roles: dict[int, dict[int, Para]]) -> dict[int, str]:
    """Pages whose last line is their printed page number: that number by PDF page."""
    folios = {}
    for n, rows in filled.items():
        if len(rows) > 1 and _FOLIO.fullmatch(text := lines[n][rows[-1]].strip()):
            folios[n] = text
            roles[n][rows[-1]] = Para(text, FOLIO)
    return folios


def _contents_pages(lines: dict[int, list[str]], filled: dict[int, list[int]]) -> list[int]:
    for n in sorted(lines):
        if any(norm(lines[n][i]) in ("contents", "tableofcontents") for i in filled[n][:3]):
            found = [n]
            while (nxt := found[-1] + 1) in lines and _mostly_entries(lines[nxt], filled[nxt]):
                found.append(nxt)
            return found
    return []


def _mostly_entries(page: list[str], rows: list[int]) -> bool:
    entries = sum(1 for i in rows if _ENTRY.match(page[i].strip()) or _NUMBERED.match(page[i]))
    return entries >= 3 and entries >= 0.4 * len(rows)


def _entries(lines: dict[int, list[str]], filled: dict[int, list[int]], contents: list[int]) -> list[_Entry]:
    """Contents entries in order. A numbered line without a page number ("40. Negation of the Kośas", followed by its
    sub-entries) is an entry too: it points where the next entry does."""
    entries: list[_Entry] = []
    for n in contents:
        for i in filled[n]:
            line = lines[n][i].strip()
            match = _ENTRY.match(line)
            if match and len(norm(match.group("text"))) >= 3:
                text, printed = match.group("text").rstrip(" .·…"), match.group("page")
            elif _NUMBERED.match(line) and len(norm(line)) >= 3:
                text, printed = line, ""
            else:
                continue
            entries.append(_Entry(n, i, text, norm(_LABEL.sub("", text, count=1)), label_of(text), printed))
    return entries


def _place(entries: list[_Entry], folios: dict[int, str], contents: list[int], pages: dict[int, str]) -> None:
    """Each entry's PDF page: the page printed with its number, else its number plus the book's usual offset
    between PDF and printed page numbers. Roman numbers only match printed roman numbers."""
    after = contents[-1] if contents else 0
    printed_at: dict[str, int] = {}
    for n in sorted(folios):
        if n > after:
            printed_at.setdefault(folios[n], n)
    offsets = Counter(n - int(f) for n, f in folios.items() if f.isdigit())
    offset = offsets.most_common(1)[0][0] if offsets and offsets.most_common(1)[0][1] >= 2 else None
    for entry in entries:
        if entry.printed in printed_at:
            entry.target = printed_at[entry.printed]
        elif entry.printed.isdigit() and offset is not None and int(entry.printed) + offset in pages:
            entry.target = int(entry.printed) + offset
    for i in range(len(entries) - 2, -1, -1):  # an entry without a page number points where the next one does
        if not entries[i].printed and entries[i].target is None:
            entries[i].target = entries[i + 1].target


def _headings(entries: list[_Entry], lines: dict[int, list[str]], filled: dict[int, list[int]],
              roles: dict[int, dict[int, Para]], contents: list[int]) -> dict[int, str]:
    """Mark each entry's heading and return its bookmark by entry (id). An entry whose heading isn't found links to
    the top of its page."""
    anchors: dict[int, str] = {}
    last = contents[-1] if contents else 0
    for number, entry in enumerate(entries, start=1):
        if entry.target is not None:
            order = [entry.target, entry.target - 1, entry.target + 1]
        else:
            order = list(range(last + 1, last + 1 + SEARCH_PAGES))
        anchor = f"chapter_{number}"
        for page in order:
            if page in contents or page not in lines:
                continue
            found = _find_heading(entry, lines[page], filled[page], roles[page])
            if found:
                kind = SUBHEADING if entry.label.isalpha() else HEADING
                text = "\n".join(lines[page][i].strip() for i in found)
                roles[page][found[0]] = Para(text, kind, anchor=anchor)
                for i in found[1:]:
                    roles[page][i] = Para("", kind)  # joined into the first line's paragraph
                below = [i for i in filled[page] if i > found[-1]][:1]
                if below and _VERSES.match(lines[page][below[0]].strip()):
                    roles[page][below[0]] = Para(lines[page][below[0]].strip(), SUBTITLE)
                anchors[id(entry)] = anchor
                last = page
                break
        else:
            if entry.target is not None and entry.target not in contents:
                anchors[id(entry)] = f"page_{entry.target}"
                rows = filled[entry.target] or [0]
                first = roles[entry.target].get(rows[0])
                if first and first.anchor:  # the page's first paragraph already has a bookmark: use it
                    anchors[id(entry)] = first.anchor
                elif first:
                    roles[entry.target][rows[0]] = Para(first.text, first.kind, anchor=anchors[id(entry)])
                else:
                    line = lines[entry.target][rows[0]] if lines[entry.target] else ""
                    roles[entry.target][rows[0]] = Para(line.strip(), BODY, anchor=anchors[id(entry)])
    return anchors


def _find_heading(entry: _Entry, page: list[str], rows: list[int], roles: dict[int, Para]) -> list[int] | None:
    """The line numbers of `entry`'s heading on this page: one line, or a heading set over two lines. Looks at the
    first lines; a lettered sub-entry ("(b) Prāṇamaya kośa") may also be further down, starting with its letter."""
    if len(entry.title) < 3:
        return None
    free = [i for i in rows if i not in roles]
    for pos, i in enumerate(free):
        top = rows.index(i) < TOP_LINES
        if len(norm(page[i])) < 3 or not top and not (entry.label.isalpha() and label_of(page[i]) == entry.label):
            continue
        candidates = [[i]] + ([[i, free[pos + 1]]] if pos + 1 < len(free) and free[pos + 1] == i + 1 else [])
        scored = [(_ratio(page, found, entry.title), found) for found in candidates]
        ratio, found = max(scored, key=lambda pair: pair[0])  # the closer of one line and two
        if ratio >= MATCH_RATIO:
            return found
    return None


def _ratio(page: list[str], rows: list[int], title: str) -> float:
    text = _LABEL.sub("", " ".join(page[j].strip() for j in rows), count=1)
    return difflib.SequenceMatcher(None, norm(text), title).ratio()


def _running_headers(lines: dict[int, list[str]], filled: dict[int, list[int]], roles: dict[int, dict[int, Para]],
                     contents: list[int], entries: list[_Entry]) -> None:
    """A page's first line is its running header when it's short and either starts at least three pages (the book's
    title) or reads like a contents entry (the chapter's title)."""
    firsts = Counter(norm(lines[n][rows[0]]) for n, rows in filled.items() if rows)
    titles = {entry.title for entry in entries}
    for n, rows in filled.items():
        if not rows or n in contents or rows[0] in roles[n] or len(rows) < 2:
            continue
        line = lines[n][rows[0]].strip()
        key = norm(line)
        if len(key) < 3 or len(line) > 60:
            continue
        if firsts[key] >= 3 or any(difflib.SequenceMatcher(None, key, t).ratio() >= MATCH_RATIO for t in titles):
            roles[n][rows[0]] = Para(line, RUNNING)


def _paras(page: list[str], roles: dict[int, Para]) -> list[Para]:
    """The page's paragraphs: each marked line on its own, the lines between them in paragraphs split at blank
    lines. A paragraph that's mostly Devanagari is a verse."""
    paras: list[Para] = []
    body: list[str] = []

    def flush() -> None:
        text = "\n".join(line.rstrip() for line in body).strip("\n")
        if text.strip():
            letters = [c for c in text if c.isalpha()]
            deva = sum(1 for c in letters if _DEVANAGARI.match(c))
            paras.append(Para(text, VERSE if letters and deva * 2 >= len(letters) else BODY))
        body.clear()

    for i, line in enumerate(page):
        if i in roles:
            flush()
            if roles[i].text or roles[i].anchor:
                paras.append(roles[i])
        elif not line.strip():
            flush()
        else:
            body.append(line)
    flush()
    return paras or [Para("")]
