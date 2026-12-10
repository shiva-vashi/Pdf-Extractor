"""The book as an editable Word file, built from its combined text.

    <output_dir>/<book_id>/<book_id>.docx

combined.txt is split at its `--- page N ---` markers and each book page starts a new Word page at the PDF's page
size, so Word's page numbers match the PDF's. The marker lines are dropped; the text keeps its line breaks. Edit
combined.txt and rebuild with --docx-only to carry the edits into the Word file.

Scanned PDFs carry no fonts, so the text uses Palatino Linotype (a close match for most printed books, and it has
the IAST marks) with Nirmala UI for Devanagari; both ship with Windows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from combine import COMBINED_FILE
from core.exceptions import PdfError

FONT = "Palatino Linotype"
DEVANAGARI_FONT = "Nirmala UI"
# The book's text size is the largest of these at which nearly every page (all but OUTLIER_SHARE) fits on one
# Word page; the few that don't are set smaller, down to MIN_FONT_SIZE_PT, so no page runs onto the next.
FONT_SIZES_PT = (10.0, 9.5, 9.0, 8.5, 8.0)
OUTLIER_SHARE = 0.02
MIN_FONT_SIZE_PT = 6.0
MARGIN_PT = 36
# Fixed line spacing, as a multiple of the font size: Devanagari needs more room for its vowel signs.
LINE_SPACING = 1.2
DEVANAGARI_LINE_SPACING = 1.35
PARAGRAPH_GAP = 0.6
FILL_LIMIT = 0.96  # fill at most this much of the page height: room for Word's own spacing and kerning
# Average character width in ems, measured on printed book text in these fonts (0.444), rounded up.
CHAR_WIDTH_EM = 0.45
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


def blocks_of(text: str) -> list[str]:
    """A page's paragraphs: blocks of lines separated by blank lines. A page without text is one empty block."""
    return [block.strip("\n") for block in re.split(r"\n\s*\n", text) if block.strip()] or [""]


def line_spacing(block: str) -> float:
    return DEVANAGARI_LINE_SPACING if _DEVANAGARI.search(block) else LINE_SPACING


def text_height(blocks: list[str], size: float, width: float) -> float:
    """Estimated height in points of `blocks` set at `size` in a column `width` points wide."""
    per_line = max(1, int(width / (size * CHAR_WIDTH_EM)))  # characters that fit on one line
    height = 0.0
    for block in blocks:
        lines = sum(max(1, -(-len(line.rstrip()) // per_line)) for line in block.split("\n"))
        height += lines * size * line_spacing(block) + size * PARAGRAPH_GAP
    return height


def fit_size(blocks: list[str], size: tuple[float, float], font: float) -> float:
    """The font size for one book page: `font`, or smaller (in half points) when its text would otherwise run onto
    a second Word page and shift every later page."""
    width, height = size[0] - 2 * MARGIN_PT, (size[1] - 2 * MARGIN_PT) * FILL_LIMIT
    while font > MIN_FONT_SIZE_PT and text_height(blocks, font, width) > height:
        font -= 0.5
    return font


def book_font_size(pages: list[tuple[list[str], tuple[float, float]]]) -> float:
    """The largest of FONT_SIZES_PT at which at most OUTLIER_SHARE of the pages need a smaller size."""
    allowed = int(len(pages) * OUTLIER_SHARE)
    for font in FONT_SIZES_PT:
        if sum(1 for blocks, size in pages if fit_size(blocks, size, font) < font) <= allowed:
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
        layout = {n: (blocks_of(pages[n]), sizes.get(n, DEFAULT_PAGE_PT)) for n in sorted(pages)}
        builder = _Builder(book_font_size(list(layout.values())))
        for page_no, (blocks, size) in layout.items():
            builder.add_page(page_no, blocks, size)
        result = DocxResult(path=docx_path(folder, book_id), pages=len(pages),
                            text_pages=sum(1 for text in pages.values() if text.strip()), font_size=builder.font,
                            shrunk_pages=builder.shrunk)
        builder.save(result.path)
    except PdfError:
        raise
    except Exception as exc:
        raise PdfError(f"couldn't write the Word file for {book_id}: {type(exc).__name__}: {exc}") from exc
    return result


class _Builder:
    """One paragraph per block of text; each book page starts on a new Word page."""

    def __init__(self, font: float) -> None:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Pt

        self.document = Document()
        body = self.document.element.body
        for paragraph in list(body.iterchildren(qn("w:p"))):
            body.remove(paragraph)  # the template's empty first paragraph would become a blank first page
        normal = self.document.styles["Normal"]
        normal.font.name = FONT
        normal.font.size = Pt(font)
        rpr = normal.element.get_or_add_rPr()
        fonts = rpr.get_or_add_rFonts()
        for attribute in ("w:ascii", "w:hAnsi", "w:eastAsia"):
            fonts.set(qn(attribute), FONT)
        fonts.set(qn("w:cs"), DEVANAGARI_FONT)  # Word sets Devanagari with the complex-script font and size
        if rpr.find(qn("w:szCs")) is None:
            size_cs = rpr.makeelement(qn("w:szCs"), {qn("w:val"): str(round(font * 2))})
            rpr.find(qn("w:sz")).addnext(size_cs)  # the schema wants szCs right after sz
        normal.paragraph_format.space_before = Pt(0)
        self.size: tuple[float, float] | None = None
        self.count = 0
        self.shrunk: list[int] = []
        self.font = font

    def _page_setup(self, size: tuple[float, float]) -> bool:
        """Set the page size; True when that took a new section (which itself starts a new page)."""
        from docx.enum.section import WD_SECTION
        from docx.shared import Pt

        if self.size == size:
            return False
        new = self.size is not None
        section = self.document.add_section(WD_SECTION.NEW_PAGE) if new else self.document.sections[-1]
        section.page_width, section.page_height = Pt(size[0]), Pt(size[1])
        for side in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
            setattr(section, side, Pt(MARGIN_PT))
        section.header_distance = section.footer_distance = Pt(MARGIN_PT / 2)
        self.size = size
        return new

    def add_page(self, page_no: int, blocks: list[str], size: tuple[float, float]) -> None:
        from docx.enum.text import WD_LINE_SPACING
        from docx.oxml.ns import qn
        from docx.shared import Pt

        new_section = self._page_setup(size)
        font = fit_size(blocks, size, self.font)
        if font < self.font:
            self.shrunk.append(page_no)
        for number, block in enumerate(blocks):
            # python-docx turns each \n into a line break, so the page keeps its lines (verses stay verses)
            paragraph = self.document.add_paragraph()
            if block:
                run = paragraph.add_run("\n".join(line.rstrip() for line in block.split("\n")))
                if font < self.font:
                    run.font.size = Pt(font)
                    rpr = run._r.get_or_add_rPr()
                    rpr.find(qn("w:sz")).addnext(rpr.makeelement(qn("w:szCs"), {qn("w:val"): str(round(font * 2))}))
            fmt = paragraph.paragraph_format
            # Exact spacing keeps every page's height predictable, so no page runs onto the next
            fmt.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            fmt.line_spacing = Pt(font * line_spacing(block))
            fmt.space_after = Pt(font * PARAGRAPH_GAP)
            if number == 0 and self.count and not new_section:
                fmt.page_break_before = True
        self.count += 1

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
