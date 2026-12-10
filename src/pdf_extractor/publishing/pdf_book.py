"""The book as a PDF, drawn by the app itself (fpdf2) from its combined text.

    <output_dir>/<book_id>/<book_id>.pdf

How the book is set comes from book_style.py, the same plan the Word file uses: one PDF page per book page at the
source PDF's page size, fonts, sizes, alignment, the running header at the top of the page and the page number at
its foot. Contents entries are links to their chapters, and chapters and lettered sub-entries are bookmarks in the
PDF's outline.

Unlike Word, fpdf2 measures every line with the real font, so each page is checked exactly: a page that would run
past the bottom is set smaller, and a page's spacing is opened up to fill it from its real height. Devanagari is
shaped by HarfBuzz (uharfbuzz), so conjuncts and vowel signs come out right.

The fonts are read from the Windows font folder (or `pdf.fonts_dir`): Palatino Linotype (pala.ttf, palab.ttf,
palai.ttf) and Nirmala UI (Nirmala.ttc).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pdf_extractor.publishing.book_structure import HEADING, SUBHEADING, Para
from pdf_extractor.publishing.book_style import (BOLD, ITALIC, LINE_SPACING, MARGIN_PT, MIN_FONT_SIZE_PT, RUNNING, SCALE, PagePlan,
                        alignment, line_spacing, own_size, paragraph_gap, plan_book, shown, stretch_for, text_area)
from pdf_extractor.publishing.book_structure import read_pages
from pdf_extractor.core.exceptions import PdfError

if TYPE_CHECKING:
    from fpdf import FPDF

# Font files by style: "" regular, "B" bold, "I" italic. Nirmala UI comes as a collection: (file, face number).
PALATINO = {"": "pala.ttf", "B": "palab.ttf", "I": "palai.ttf"}
NIRMALA = {"": ("Nirmala.ttc", 0), "B": ("Nirmala.ttc", 1)}
_BODY_FONT, _DEVANAGARI_FONT = "palatino", "nirmala"
_ALIGN = {"center": "C", "justify": "J", "left": "L"}


@dataclass
class PdfResult:
    path: Path
    pages: int = 0
    font_size: float = 0.0  # the book's text size in points
    shrunk_pages: list[int] = field(default_factory=list)  # pages set smaller to fit on one page
    links: int = 0  # contents entries linked to their chapters
    bookmarks: int = 0  # chapters in the PDF's outline


def pdf_path(folder: Path, book_id: str) -> Path:
    return folder / f"{book_id}.pdf"


def fonts_folder(configured: Path | None) -> Path:
    """`configured`, else Windows' font folder."""
    return configured if configured is not None else Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def write_pdf(folder: Path, book_id: str, sizes: dict[int, tuple[float, float]],
              fonts_dir: Path | None = None) -> PdfResult:
    """Write `folder`/<book_id>.pdf from `folder`/combined.txt. Raises PdfError on failure."""
    pages = read_pages(folder)
    fonts = fonts_folder(fonts_dir)
    missing = sorted({name for name in [*PALATINO.values(), *(f for f, _ in NIRMALA.values())]
                      if not (fonts / name).is_file()})
    if missing:
        raise PdfError(f"can't make the PDF: font file(s) {', '.join(missing)} not found in {fonts} "
                       "(set pdf.fonts_dir to a folder that has them)")
    try:
        plan = plan_book(pages, sizes)
        drawer = _Drawer(fonts, book_id)
        result = PdfResult(path=pdf_path(folder, book_id), pages=len(plan.pages), font_size=plan.font)
        for page in plan.pages:
            if drawer.add_page(page, plan.font) < plan.font:
                result.shrunk_pages.append(page.number)
        result.links, result.bookmarks = drawer.finish()
        drawer.save(result.path)
        drawer.measured.clear()
    except PdfError:
        raise
    except Exception as exc:
        raise PdfError(f"couldn't write the PDF for {book_id}: {type(exc).__name__}: {exc}") from exc
    return result


def _book_pdf() -> FPDF:
    """An FPDF that sets its font again at the start of every line of text.

    fpdf2 (2.9.0) draws a fallback-font run (Devanagari in Nirmala UI) inside a line by switching the font within
    that line's text object, but the switch outlives the line: PDF keeps the font set by Tf after ET. fpdf2 still
    believes the main font is current, so it doesn't set it again, and the next line of Palatino text is written
    with Nirmala UI's glyph numbers, which shows as garbage. Forgetting that the font is set after each line makes
    fpdf2 set it again before the next one."""
    from fpdf import FPDF

    class BookPdf(FPDF):
        def _render_styled_text_line(self, *args: Any, **kwargs: Any) -> Any:
            drawn = super()._render_styled_text_line(*args, **kwargs)
            self.current_font_is_set_on_page = False
            return drawn

    return BookPdf(unit="pt")


class _Drawer:
    """Draws each planned page; links and bookmarks are tied up once every page is drawn."""

    def __init__(self, fonts: Path, book_id: str) -> None:
        self.pdf: FPDF = _book_pdf()
        self.pdf.set_auto_page_break(False)  # one PDF page per book page: the plan sizes text to fit
        self.pdf.c_margin = 0  # no padding inside cells: text sits exactly on the margins, as in the Word file
        self.pdf.set_title(book_id)
        self.pdf.set_creator("Pdf-Extractor")
        for style, name in PALATINO.items():
            self.pdf.add_font(_BODY_FONT, style, fonts / name)
        for style, (name, face) in NIRMALA.items():
            self.pdf.add_font(_DEVANAGARI_FONT, style, fonts / name, collection_font_number=face)
        self.pdf.set_fallback_fonts([_DEVANAGARI_FONT], exact_match=False)  # Devanagari in any paragraph
        self.pdf.set_text_shaping(True)
        self.links: dict[str, int] = {}  # bookmark name -> fpdf link id
        self.targets: set[str] = set()  # bookmark names placed on a page
        self.used: set[str] = set()  # bookmark names linked from the contents
        self.bookmarks = 0
        self.measured: dict[tuple[int, float, float], int] = {}  # (paragraph id, size, width) -> lines
        self.widths: dict[tuple[str, str, float], float] = {}  # (text, style, size) -> width in points

    # -- measuring ----------------------------------------------------------------------------------------------

    def _font(self, para: Para, size: float) -> None:
        self.pdf.set_font(_BODY_FONT, "B" if para.kind in BOLD else "", size)

    def _lines(self, para: Para, font: float, width: float) -> int:
        """How many lines the paragraph takes, measured with the real font (once per size)."""
        key = (id(para), font, width)
        if key not in self.measured:
            self.measured[key] = self._measure(para, font, width)
        return self.measured[key]

    def _measure(self, para: Para, font: float, width: float) -> int:
        """How many lines the paragraph takes."""
        size = own_size(para, font)
        style = "B" if para.kind in BOLD else ""
        if para.page_ref:  # a contents entry: its title, leaving room for the dotted leader and page number
            width -= self._width(f" .... {para.page_ref}", style, size)
        text = shown(para)
        return len(self._wrap(text, style, size, width)) if text else 1

    def _wrap(self, text: str, style: str, size: float, width: float) -> list[str]:
        """The lines `text` breaks into, by greedy word wrap as fpdf2 breaks them, from cached word widths. Much
        faster than a dry-run layout, and safe: fpdf2's dry run can switch to the Devanagari fallback font without
        writing the switch, leaving later Palatino text drawn with the wrong glyphs."""
        space = self._width(" ", style, size)
        lines: list[str] = []
        for line in text.split("\n"):
            current: list[str] = []
            used = 0.0
            for word in line.split(" "):
                word_width = self._width(word, style, size)
                if current and used + space + word_width > width:
                    lines.append(" ".join(current))
                    current, used = [word], word_width
                else:
                    current.append(word)
                    used = used + space + word_width if len(current) > 1 else word_width
                lines.extend([""] * int(word_width // width))  # a word wider than the line is broken
            lines.append(" ".join(current))
        return lines

    def _width(self, text: str, style: str, size: float) -> float:
        key = (text, style, size)
        if key not in self.widths:
            self.pdf.set_font(_BODY_FONT, style, size)
            self.widths[key] = self.pdf.get_string_width(text)
        return self.widths[key]

    def _height(self, paras: list[Para], font: float, width: float) -> float:
        return sum(self._lines(p, font, width) * own_size(p, font) * line_spacing(p.text) + paragraph_gap(p, font)
                   for p in paras)

    # -- drawing ------------------------------------------------------------------------------------------------

    def add_page(self, page: PagePlan, book_font: float) -> float:
        """Draw one book page; returns the body size it was set at (smaller than the book's when crowded)."""
        pdf = self.pdf
        pdf.add_page(format=page.size)  # first: fpdf2 measures text on a page
        width, room = text_area(page.size)
        font = page.font
        while font > MIN_FONT_SIZE_PT and self._height(page.paras, font, width) > room:
            font -= 0.5
        stretch = stretch_for(self._height(page.paras, font, width), room)
        self._margin_text(page.header, MARGIN_PT / 2, book_font, italic=RUNNING in ITALIC)
        footer_size = book_font * SCALE[RUNNING]
        self._margin_text(page.footer, page.size[1] - MARGIN_PT / 2 - footer_size * LINE_SPACING, book_font,
                          italic=False)
        pdf.set_xy(MARGIN_PT, MARGIN_PT)
        for para in page.paras:
            self._paragraph(para, font, stretch, width)
        return font

    def _margin_text(self, text: str, y: float, book_font: float, italic: bool) -> None:
        if not text:
            return
        size = book_font * SCALE[RUNNING]
        self.pdf.set_font(_BODY_FONT, "I" if italic else "", size)
        self.pdf.set_xy(MARGIN_PT, y)
        width = self.pdf.w - 2 * MARGIN_PT
        self.pdf.multi_cell(width, size * LINE_SPACING, text, align="C", new_x="LMARGIN", new_y="NEXT")

    def _paragraph(self, para: Para, font: float, stretch: float, width: float) -> None:
        pdf = self.pdf
        own = own_size(para, font)
        height = own * line_spacing(para.text) * stretch
        if para.anchor:
            self.targets.add(para.anchor)
            pdf.set_link(self._link(para.anchor), y=pdf.get_y(), page=pdf.page)
        if para.kind in (HEADING, SUBHEADING):  # chapters and sub-entries in the PDF's outline
            self._font(para, own)
            pdf.start_section(" ".join(para.text.split()), level=0 if para.kind == HEADING else 1, strict=False)
            self.bookmarks += 1
        self._font(para, own)
        pdf.set_x(MARGIN_PT)
        text = shown(para)
        if para.page_ref:
            self._entry(para, text, height, width)
        elif text:
            link = self._link(para.link) if para.link else ""  # an entry without a page number links too
            if para.link:
                self.used.add(para.link)
            pdf.multi_cell(width, height, text, align=_ALIGN[alignment(para)], link=link, new_x="LMARGIN",
                           new_y="NEXT")
        else:
            pdf.set_y(pdf.get_y() + height)
        pdf.set_y(pdf.get_y() + paragraph_gap(para, font) * stretch)

    def _entry(self, para: Para, text: str, height: float, width: float) -> None:
        """A contents entry: its title, a dotted leader and its page number at the right, all one link."""
        pdf = self.pdf
        link = self._link(para.link) if para.link else ""
        if para.link:
            self.used.add(para.link)
        number = pdf.get_string_width(para.page_ref)
        title_width = width - number - pdf.get_string_width(" ....")
        style = "B" if para.kind in BOLD else ""
        size = pdf.font_size_pt
        lines = self._wrap(text, style, size, title_width)
        self._font(para, size)
        pdf.multi_cell(title_width, height, text, align="L", link=link, new_x="LMARGIN", new_y="NEXT")
        bottom = pdf.get_y()
        pdf.set_y(bottom - height)  # back to the title's last line for the leader and the page number
        end = MARGIN_PT + self._width(lines[-1], style, size)
        dot = pdf.get_string_width(".")
        dots = max(0, int((MARGIN_PT + width - number - end - dot) / dot))
        pdf.set_x(MARGIN_PT + width - number - dots * dot)
        pdf.cell(dots * dot, height, "." * dots, link=link)
        pdf.cell(number, height, para.page_ref, align="R", link=link)
        pdf.set_xy(MARGIN_PT, bottom)

    def _link(self, name: str) -> int:
        if name not in self.links:
            self.links[name] = self.pdf.add_link()
        return self.links[name]

    def finish(self) -> tuple[int, int]:
        """Point any link whose bookmark was never placed at the first page; return (links, bookmarks)."""
        for name, link in self.links.items():
            if name not in self.targets:
                self.pdf.set_link(link, page=1)
        return len(self.used & self.targets), self.bookmarks

    def save(self, path: Path) -> None:
        import logging

        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / (path.name + ".tmp")
        # fontTools warns that it can't subset Nirmala UI's MERG table (it's dropped; the text is unaffected)
        logging.getLogger("fontTools.subset").setLevel(logging.ERROR)
        try:
            self.pdf.output(str(tmp))
            tmp.replace(path)
        except PermissionError as exc:
            tmp.unlink(missing_ok=True)
            raise PdfError(f"can't replace {path.name}: close it in your PDF viewer and run again") from exc
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
