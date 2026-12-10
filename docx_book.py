"""The book as an editable Word file, built from its combined text.

    <output_dir>/<book_id>/<book_id>.docx

combined.txt is split at its `--- page N ---` markers and each book page starts a new Word page at the PDF's page
size, so Word's page numbers match the PDF's. The marker lines are dropped. Edit
combined.txt and rebuild with --docx-only to carry the edits into the Word file.

Scanned PDFs carry no fonts, so the text uses Palatino Linotype (a close match for most printed books, and it has
the IAST marks) with Nirmala UI for Devanagari; both ship with Windows.

The book's structure (book_structure.py) sets it like a printed book: chapter headings bold and centred as Word
headings (so they show in Word's navigation pane and become PDF bookmarks), each contents entry a link to its
chapter with a dotted leader to its page number, running headers small and italic, page numbers and Devanagari
verses centred, and prose justified: a prose paragraph's lines are joined and Word wraps it. Each book page is a
Word section, with its running header in the Word header and its printed page number in the footer, and its line
spacing opened up so the text fills the page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from book_structure import (BODY, BOLD, CENTRED, ENTRY, FOLIO, HEADING, RUNNING, SCALE, SUBHEADING, Para, blocks_of,
                            lay_out)
from combine import COMBINED_FILE
from core.exceptions import PdfError

if TYPE_CHECKING:
    from docx.oxml.text.font import CT_RPr
    from docx.text.font import Font
    from docx.text.paragraph import Paragraph

__all__ = ["DocxResult", "blocks_of", "book_font_size", "docx_path", "fit_size", "pdf_page_sizes", "spread",
           "split_pages", "text_height", "write_docx"]

FONT = "Palatino Linotype"
DEVANAGARI_FONT = "Nirmala UI"
# The book's text size is the largest of these at which nearly every page (all but OUTLIER_SHARE) fits on one
# Word page; the few that don't are set smaller, down to MIN_FONT_SIZE_PT, so no page runs onto the next.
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
_VERSE_END = re.compile(r"\(\d+\)$")  # a transliterated verse ends with its number: "... jadam. (117)"
FILL_LIMIT = 0.96  # fill at most this much of the page height: room for Word's own spacing and kerning
# Average character width in ems, measured on printed book text in these fonts (0.444), rounded up.
CHAR_WIDTH_EM = 0.45
# Word wraps prose at word ends, so a wrapped line holds a little less than the column's width of text.
WRAP_FILL = 0.93
_DEVANAGARI = re.compile("[\u0900-\u097F]")
DEFAULT_PAGE_PT = (432.0, 648.0)  # 6 x 9 inches, a common book size, when the PDF's own size can't be read
_MARKER = re.compile(r"^--- page (\d+)(?: \((?:no text|missing|unreadable)\))? ---$")


@dataclass
class DocxResult:
    path: Path
    pages: int = 0
    text_pages: int = 0
    font_size: float = 0.0  # the book's text size in points
    shrunk_pages: list[int] = field(default_factory=list)  # pages set smaller to fit on one Word page


def docx_path(folder: Path, book_id: str) -> Path:
    return folder / f"{book_id}.docx"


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


def line_spacing(block: str) -> float:
    return DEVANAGARI_LINE_SPACING if _DEVANAGARI.search(block) else LINE_SPACING


def flows(para: Para) -> bool:
    """Prose flows and is justified, like a printed page: its lines are joined and Word wraps them. A paragraph with
    much shorter lines (a list, a verse), only short lines (a title page) or a transliterated verse keeps its lines
    and stays left-aligned."""
    if para.kind != BODY:
        return False
    lines = [line.strip() for line in para.text.split("\n")]
    if len(lines) < 2 or _VERSE_END.search(lines[-1]):
        return False
    longest = max(len(line) for line in lines)
    return longest >= PROSE_LINE and min(len(line) for line in lines[:-1]) >= JUSTIFY_SHARE * longest


def shown(para: Para) -> str:
    """The paragraph's text as set: prose joined into one flowing line (the scans have no words split over lines),
    anything else line by line."""
    if flows(para):
        return " ".join(line.strip() for line in para.text.split("\n"))
    return "\n".join(line.rstrip() for line in para.text.split("\n"))


def paragraph_gap(para: Para, size: float) -> float:
    """Space after a paragraph: none between contents entries, so the contents keep their printed density."""
    return 0.0 if para.kind == ENTRY else size * PARAGRAPH_GAP


def in_margins(para: Para) -> bool:
    """Running headers and page numbers go in the page's Word header and footer, not its text."""
    return para.kind in (RUNNING, FOLIO)


def text_height(paras: list[Para], size: float, width: float) -> float:
    """Estimated height in points of `paras` set at body size `size` in a column `width` points wide (without the
    running header and page number, which sit in the margins)."""
    height = 0.0
    for para in paras:
        if in_margins(para):
            continue
        own = size * SCALE.get(para.kind, 1.0)
        per_line = width / (own * CHAR_WIDTH_EM)  # characters that fit on one line
        per_line = max(1, int(per_line * WRAP_FILL if flows(para) else per_line))
        text = f"{para.text} .... {para.page_ref}" if para.page_ref else shown(para)
        lines = sum(max(1, -(-len(line.rstrip()) // per_line)) for line in text.split("\n"))
        height += lines * own * line_spacing(para.text) + paragraph_gap(para, size)
    return height


def _area(size: tuple[float, float]) -> tuple[float, float]:
    """The text area's width, and the height the text may fill."""
    return size[0] - 2 * MARGIN_PT, (size[1] - 2 * MARGIN_PT) * FILL_LIMIT


def fit_size(paras: list[Para], size: tuple[float, float], font: float) -> float:
    """The font size for one book page: `font`, or smaller (in half points) when its text would otherwise run onto
    a second Word page and shift every later page."""
    width, height = _area(size)
    while font > MIN_FONT_SIZE_PT and text_height(paras, font, width) > height:
        font -= 0.5
    return font


def spread(paras: list[Para], size: tuple[float, float], font: float) -> float:
    """How much to open up the page's line spacing and paragraph gaps so its text fills the page: 1 (no change) up
    to MAX_SPREAD. Pages filling less than FILL_FROM at normal spacing keep it."""
    width, height = _area(size)
    used = text_height(paras, font, width)
    if used <= 0 or used < FILL_FROM * height:
        return 1.0
    return max(1.0, min(MAX_SPREAD, height / used))


def book_font_size(pages: list[tuple[list[Para], tuple[float, float]]]) -> float:
    """The largest of FONT_SIZES_PT at which at most OUTLIER_SHARE of the pages need a smaller size."""
    allowed = int(len(pages) * OUTLIER_SHARE)
    for font in FONT_SIZES_PT:
        if sum(1 for paras, size in pages if fit_size(paras, size, font) < font) <= allowed:
            return font
    return FONT_SIZES_PT[-1]


def pdf_page_sizes(pdf_path: Path) -> dict[int, tuple[float, float]]:
    """Each page's size in points; empty when the PDF can't be read (the default size is used instead)."""
    try:
        import pymupdf

        with pymupdf.open(pdf_path) as doc:
            return {n: (page.rect.width, page.rect.height) for n, page in enumerate(doc, start=1)}
    except Exception:
        return {}


def write_docx(folder: Path, book_id: str, sizes: dict[int, tuple[float, float]]) -> DocxResult:
    """Write `folder`/<book_id>.docx from `folder`/combined.txt. Raises PdfError on failure."""
    source = folder / COMBINED_FILE
    if not source.is_file():
        raise PdfError(f"no combined text to build the Word file from: {source} doesn't exist")
    try:
        pages = split_pages(source.read_text(encoding="utf-8"))
        if not pages:
            raise PdfError(f"{source} has no '--- page N ---' markers")
        structure = lay_out(pages)
        layout = {n: (structure[n], sizes.get(n, DEFAULT_PAGE_PT)) for n in sorted(pages)}
        builder = _Builder(book_font_size(list(layout.values())))
        for page_no, (paras, size) in layout.items():
            builder.add_page(page_no, paras, size)
        result = DocxResult(path=docx_path(folder, book_id), pages=len(pages),
                            text_pages=sum(1 for text in pages.values() if text.strip()), font_size=builder.font,
                            shrunk_pages=builder.shrunk)
        builder.save(result.path)
    except PdfError:
        raise
    except Exception as exc:
        raise PdfError(f"couldn't write the Word file for {book_id}: {type(exc).__name__}: {exc}") from exc
    return result


def _set_fonts(rpr: CT_RPr) -> None:
    """Palatino for Latin text, Nirmala UI for Devanagari."""
    from docx.oxml.ns import qn

    fonts = rpr.get_or_add_rFonts()
    for attribute in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        fonts.attrib.pop(qn(attribute), None)  # a theme font would override the named one
    for attribute in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        fonts.set(qn(attribute), FONT)
    fonts.set(qn("w:cs"), DEVANAGARI_FONT)  # Word sets Devanagari with the complex-script font and size


def _set_size(font: Font, rpr: CT_RPr, size: float) -> None:
    """The text size, for Latin text and (szCs) Devanagari alike."""
    from docx.oxml.ns import qn
    from docx.shared import Pt

    font.size = Pt(size)
    old = rpr.find(qn("w:szCs"))
    if old is not None:
        rpr.remove(old)
    sz = rpr.find(qn("w:sz"))
    assert sz is not None  # font.size just set it
    sz.addnext(rpr.makeelement(qn("w:szCs"), {qn("w:val"): str(round(size * 2))}))  # the schema wants it after sz


class _Builder:
    """One paragraph per paragraph of the page's layout; each book page is a Word section and page of its own."""

    def __init__(self, font: float) -> None:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Pt

        self.document = Document()
        body = self.document.element.body
        for paragraph in list(body.iterchildren(qn("w:p"))):
            body.remove(paragraph)  # the template's empty first paragraph would become a blank first page
        from docx.shared import RGBColor

        normal = self.document.styles["Normal"]
        normal.font.name = FONT
        _set_fonts(normal.element.get_or_add_rPr())
        _set_size(normal.font, normal.element.get_or_add_rPr(), font)
        normal.paragraph_format.space_before = Pt(0)
        for name in ("Heading 1", "Heading 2"):  # book headings: the body font in black, not the template's blue
            style = self.document.styles[name]
            style.font.bold, style.font.italic = True, False
            style.font.color.rgb = RGBColor(0, 0, 0)
            _set_fonts(style.element.get_or_add_rPr())
            style.paragraph_format.space_before = Pt(0)
        self.bookmarks = 0
        self.count = 0
        self.shrunk: list[int] = []
        self.font = font

    def _page_setup(self, size: tuple[float, float], header: str, footer: str) -> None:
        """Each book page is a Word section of its own (which starts a new page), at its PDF page's size, with its
        running header in the Word header and its page number in the footer."""
        from docx.shared import Pt

        if self.count:
            self._section_break()
        section = self.document.sections[-1]
        section.page_width, section.page_height = Pt(size[0]), Pt(size[1])
        for side in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
            setattr(section, side, Pt(MARGIN_PT))
        section.header_distance = section.footer_distance = Pt(MARGIN_PT / 2)
        for part, text, italic in ((section.header, header, True), (section.footer, footer, False)):
            part.is_linked_to_previous = False  # its own text, even when empty
            self._margin_text(part.paragraphs[0], text, italic)

    def _section_break(self) -> None:
        """End the previous page's section on its own last paragraph. (python-docx's add_section adds an empty
        paragraph for the break, a blank line that would take room on every page.) The new section starts without
        header and footer references, as in add_section."""
        body = self.document.element.body
        sentinel = body.get_or_add_sectPr()
        body.p_lst[-1].set_sectPr(sentinel.clone())
        for reference in sentinel.xpath("w:headerReference|w:footerReference"):
            sentinel.remove(reference)

    def _margin_text(self, paragraph: Paragraph, text: str, italic: bool) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
        from docx.shared import Pt

        own = self.font * SCALE[RUNNING]
        if text:
            run = paragraph.add_run(text)
            _set_size(run.font, run._r.get_or_add_rPr(), own)
            run.font.italic = italic or None
        fmt = paragraph.paragraph_format
        fmt.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        fmt.line_spacing = Pt(own * LINE_SPACING)
        fmt.space_after = Pt(0)

    def add_page(self, page_no: int, paras: list[Para], size: tuple[float, float]) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
        from docx.shared import Pt

        header = "\n".join(p.text for p in paras if p.kind == RUNNING)
        footer = "\n".join(p.text for p in paras if p.kind == FOLIO)
        self._page_setup(size, header, footer)
        text = [para for para in paras if not in_margins(para)] or [Para("")]
        font = fit_size(text, size, self.font)
        if font < self.font:
            self.shrunk.append(page_no)
        stretch = spread(text, size, font)
        for para in text:
            style = {HEADING: "Heading 1", SUBHEADING: "Heading 2"}.get(para.kind)
            paragraph = self.document.add_paragraph(style=style)
            own = font * SCALE.get(para.kind, 1.0)
            if para.text:
                # python-docx turns each \n into a line break, so verses and lists keep their lines
                shown_text = shown(para)
                run = paragraph.add_run(f"{shown_text}\t{para.page_ref}" if para.page_ref else shown_text)
                if own != self.font:
                    _set_size(run.font, run._r.get_or_add_rPr(), own)
                run.font.bold = True if para.kind in BOLD else None
                if para.link:
                    self._link(paragraph, para.link)
            if para.anchor:
                self._bookmark(paragraph, para.anchor)
            fmt = paragraph.paragraph_format
            # Exact spacing keeps every page's height predictable, so no page runs onto the next
            fmt.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            fmt.line_spacing = Pt(own * line_spacing(para.text) * stretch)
            fmt.space_after = Pt(paragraph_gap(para, font) * stretch)
            fmt.keep_with_next = False  # headings: the page break is the book's, not Word's
            if para.kind in CENTRED:
                fmt.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif flows(para):
                fmt.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            if para.page_ref:
                fmt.tab_stops.add_tab_stop(Pt(size[0] - 2 * MARGIN_PT), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        self.count += 1

    def _bookmark(self, paragraph: Paragraph, name: str) -> None:
        """A bookmark around the paragraph's text, for contents links to jump to."""
        from docx.oxml.ns import qn

        p = paragraph._p
        attrs = {qn("w:id"): str(self.bookmarks)}
        start = p.makeelement(qn("w:bookmarkStart"), {**attrs, qn("w:name"): name})
        ppr = p.find(qn("w:pPr"))
        if ppr is not None:
            ppr.addnext(start)  # the schema wants pPr first
        else:
            p.insert(0, start)
        p.append(p.makeelement(qn("w:bookmarkEnd"), attrs))
        self.bookmarks += 1

    @staticmethod
    def _link(paragraph: Paragraph, anchor: str) -> None:
        """Make the paragraph's text a link to the bookmark `anchor` (Ctrl+click in Word; a plain click in a PDF)."""
        from docx.oxml.ns import qn

        p = paragraph._p
        link = p.makeelement(qn("w:hyperlink"), {qn("w:anchor"): anchor, qn("w:history"): "1"})
        runs = p.findall(qn("w:r"))
        runs[0].addprevious(link)
        for run in runs:
            link.append(run)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / (path.name + ".tmp")
        try:
            self.document.save(str(tmp))
            tmp.replace(path)
        except PermissionError as exc:
            tmp.unlink(missing_ok=True)
            raise PdfError(f"can't replace {path.name}: close it in Word (or any other program) and run again") from exc
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
