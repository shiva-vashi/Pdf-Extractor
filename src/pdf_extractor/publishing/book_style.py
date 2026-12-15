"""How a book is set, shared by the Word file and the HTML: fonts, text sizes, spacing, alignment, what goes in the
page's header and footer, and the size each page is set at so it fits on one page.

book_structure.py says what each paragraph is (a heading, a contents entry, prose, a verse, a running header);
this module says how it looks. docx_book.py and html_book.py only turn the plan into their format, so a change
here (a heading's size, the line spacing) changes both.

Scanned PDFs carry no fonts, so the text uses Palatino Linotype (a close match for most printed books, and it has
the IAST marks) with Nirmala UI for Devanagari; both ship with Windows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from pdf_extractor.publishing.book_structure import (BODY, ENTRY, FOLIO, HEADING, RUNNING, SUBHEADING, SUBTITLE, TITLE, VERSE, Para,
                            lay_out)

FONT = "Palatino Linotype"
DEVANAGARI_FONT = "Nirmala UI"
CENTRED = frozenset({VERSE, TITLE, HEADING, SUBHEADING, SUBTITLE, RUNNING, FOLIO})
BOLD = frozenset({TITLE, HEADING, SUBHEADING})
ITALIC = frozenset({RUNNING})
SCALE = {TITLE: 1.3, HEADING: 1.3, SUBHEADING: 1.1, RUNNING: 0.85, FOLIO: 0.85}  # text size against the body's
# The book's text size is the largest of these at which nearly every page (all but OUTLIER_SHARE) fits on one
# page; the few that don't are set smaller, down to MIN_FONT_SIZE_PT, so no page runs onto the next.
FONT_SIZES_PT = (11.0, 10.5, 10.0, 9.5, 9.0, 8.5, 8.0)
OUTLIER_SHARE = 0.05
MIN_FONT_SIZE_PT = 6.0
MARGIN_PT = 36
# Fixed line spacing, as a multiple of the font size: Devanagari needs more room for its vowel signs.
LINE_SPACING = 1.2
DEVANAGARI_LINE_SPACING = 1.35
PARAGRAPH_GAP = 0.6
# A page whose text fills at least FILL_FROM of the page has its line spacing and paragraph gaps opened up, by at
# most MAX_SPREAD, so the text fills the page as in print instead of stopping half way. A shorter page (a chapter's
# last) keeps the normal spacing.
FILL_FROM = 0.5
MAX_SPREAD = 1.35
JUSTIFY_SHARE = 0.6  # prose: a body paragraph whose lines (all but the last) are at least this share of its longest
PROSE_LINE = 40  # prose has full lines: shorter ones (a title page, a heading) keep their lines
# A line this much longer than the paragraph's usual line is two printed lines joined where a word was hyphenated
# over the line end (see scoring/normalize.py); it says nothing about whether the paragraph is prose.
JOINED_LINE = 1.6
# A list item: its label ("(1)", "1.", "(a)", "a)", "(iv)") hangs in a gutter this many ems wide, and every line of
# its text lines up after it, as in print.
LIST_HANG_EM = 2.2
_LIST_LABEL = re.compile(r"^\s*(\((?:\d{1,2}|[a-z]|[ivx]{1,4})\)|\d{1,2}[.)]|[a-z][.)])(?:\s+(?=\S)|(?=[A-Z]))")
_VERSE_END = re.compile(r"\(\d+\)$")  # a transliterated verse ends with its number: "... jadam. (117)"
FILL_LIMIT = 0.96  # fill at most this much of the page height: room for the renderer's own spacing and kerning
# Average character width in ems, measured on printed book text in these fonts (0.444), rounded up.
CHAR_WIDTH_EM = 0.45
# Prose wraps at word ends, so a wrapped line holds a little less than the column's width of text.
WRAP_FILL = 0.93
_DEVANAGARI = re.compile("[ऀ-ॿ]")
DEFAULT_PAGE_PT = (432.0, 648.0)  # 6 x 9 inches, a common book size, when the PDF's own size can't be read

Size = tuple[float, float]


@dataclass
class PagePlan:
    """One book page as it is set."""

    number: int
    paras: list[Para]  # the page's text, without its running header and page number
    size: Size  # page width and height in points
    font: float  # its body text size: the book's, or smaller when the page is crowded
    stretch: float  # how much its line spacing and paragraph gaps are opened up (1: not at all)
    header: str = ""  # the running header, set in the page's header
    footer: str = ""  # the printed page number, set in the page's footer


@dataclass
class BookPlan:
    font: float  # the book's text size in points
    pages: list[PagePlan] = field(default_factory=list)

    @property
    def shrunk_pages(self) -> list[int]:
        """Pages set smaller than the book's size to fit on one page."""
        return [page.number for page in self.pages if page.font < self.font]


def line_spacing(text: str) -> float:
    return DEVANAGARI_LINE_SPACING if _DEVANAGARI.search(text) else LINE_SPACING


def flows(para: Para) -> bool:
    """Prose flows and is justified, like a printed page: its lines are joined and wrapped again. A paragraph with
    much shorter lines (a list, a verse), only short lines (a title page) or a transliterated verse keeps its lines
    and stays left-aligned."""
    if para.kind != BODY:
        return False
    lines = [line.strip() for line in para.text.split("\n")]
    if len(lines) < 2 or _VERSE_END.search(lines[-1]):
        return False
    body = sorted(len(line) for line in lines[:-1])
    usual = body[len(body) // 2]
    lengths = [len(line) for line in lines if len(line) <= JOINED_LINE * usual]
    full = [length for length in body if length <= JOINED_LINE * usual]
    longest = max(lengths)
    return longest >= PROSE_LINE and min(full) >= JUSTIFY_SHARE * longest


def list_label(para: Para) -> str:
    """The label of a list item ("(1)", "1.", "(a)"): a prose paragraph, or a single line, that starts with one.
    Empty otherwise; a list of short lines keeps its lines."""
    if not (flows(para) or (para.kind == BODY and "\n" not in para.text.strip())):
        return ""
    match = _LIST_LABEL.match(para.text)
    return match.group(1) if match else ""


def list_item_text(para: Para) -> str:
    """A list item's text after its label, joined like prose."""
    return shown(para)[len(list_label(para)):].lstrip()


def shown(para: Para) -> str:
    """The paragraph's text as set: prose joined into one flowing line (the scans have no words split over lines),
    anything else line by line."""
    if flows(para):
        return " ".join(line.strip() for line in para.text.split("\n"))
    return "\n".join(line.rstrip() for line in para.text.split("\n"))


def alignment(para: Para) -> str:
    """"center", "justify" or "left"."""
    if para.kind in CENTRED:
        return "center"
    return "justify" if flows(para) else "left"


def own_size(para: Para, font: float) -> float:
    """The paragraph's text size when the body is set at `font`."""
    return font * SCALE.get(para.kind, 1.0)


def paragraph_gap(para: Para, size: float) -> float:
    """Space after a paragraph: none between contents entries, so the contents keep their printed density."""
    return 0.0 if para.kind == ENTRY else size * PARAGRAPH_GAP


def in_margins(para: Para) -> bool:
    """Running headers and page numbers go in the page's header and footer, not its text."""
    return para.kind in (RUNNING, FOLIO)


def text_area(size: Size) -> Size:
    """The text area's width, and the height the text may fill."""
    return size[0] - 2 * MARGIN_PT, (size[1] - 2 * MARGIN_PT) * FILL_LIMIT


def text_height(paras: list[Para], size: float, width: float) -> float:
    """Estimated height in points of `paras` set at body size `size` in a column `width` points wide (without the
    running header and page number, which sit in the margins)."""
    height = 0.0
    for para in paras:
        if in_margins(para):
            continue
        own = own_size(para, size)
        hang = own * LIST_HANG_EM if list_label(para) else 0.0
        per_line = (width - hang) / (own * CHAR_WIDTH_EM)  # characters that fit on one line
        per_line = max(1, int(per_line * WRAP_FILL if flows(para) else per_line))
        text = f"{para.text} .... {para.page_ref}" if para.page_ref else shown(para)
        lines = sum(max(1, -(-len(line.rstrip()) // per_line)) for line in text.split("\n"))
        height += lines * own * line_spacing(para.text) + paragraph_gap(para, size)
    return height


def fit_size(paras: list[Para], size: Size, font: float) -> float:
    """The font size for one book page: `font`, or smaller (in half points) when its text would otherwise run onto
    a second page and shift every later page."""
    width, height = text_area(size)
    while font > MIN_FONT_SIZE_PT and text_height(paras, font, width) > height:
        font -= 0.5
    return font


def stretch_for(used: float, height: float) -> float:
    """How much to open up spacing so text `used` points tall fills `height`: 1 (no change) up to MAX_SPREAD.
    Text filling less than FILL_FROM of the height keeps normal spacing."""
    if used <= 0 or used < FILL_FROM * height:
        return 1.0
    return max(1.0, min(MAX_SPREAD, height / used))


def spread(paras: list[Para], size: Size, font: float) -> float:
    """How much to open up the page's line spacing and paragraph gaps so its text fills the page."""
    width, height = text_area(size)
    return stretch_for(text_height(paras, font, width), height)


def book_font_size(pages: list[tuple[list[Para], Size]]) -> float:
    """The largest of FONT_SIZES_PT at which at most OUTLIER_SHARE of the pages need a smaller size."""
    allowed = int(len(pages) * OUTLIER_SHARE)
    for font in FONT_SIZES_PT:
        if sum(1 for paras, size in pages if fit_size(paras, size, font) < font) <= allowed:
            return font
    return FONT_SIZES_PT[-1]


def plan_book(pages: dict[int, str], sizes: dict[int, Size]) -> BookPlan:
    """The whole book as it is set: each page's text, size, header and footer, at sizes `sizes` (the PDF's page
    sizes; DEFAULT_PAGE_PT for pages without one)."""
    structure = lay_out(pages)
    texts = {n: ([p for p in structure[n] if not in_margins(p)] or [Para("")], sizes.get(n, DEFAULT_PAGE_PT))
             for n in sorted(pages)}
    plan = BookPlan(book_font_size(list(texts.values())))
    for n, (paras, size) in texts.items():
        font = fit_size(paras, size, plan.font)
        plan.pages.append(PagePlan(
            n, paras, size, font, spread(paras, size, font),
            header="\n".join(p.text for p in structure[n] if p.kind == RUNNING),
            footer="\n".join(p.text for p in structure[n] if p.kind == FOLIO)))
    return plan


def pdf_page_sizes(pdf_path: Path) -> dict[int, Size]:
    """Each page's size in points; empty when the PDF can't be read (the default size is used instead)."""
    try:
        import pymupdf

        with pymupdf.open(pdf_path) as doc:
            return {n: (page.rect.width, page.rect.height) for n, page in enumerate(doc, start=1)}
    except Exception:
        return {}
