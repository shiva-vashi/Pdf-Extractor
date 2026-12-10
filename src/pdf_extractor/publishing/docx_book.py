"""The book as an editable Word file, built from its combined text.

    <output_dir>/<book_id>/<book_id>.docx

Each book page is a Word section and page of its own at the PDF's page size, so Word's page numbers match the
PDF's. Edit combined.txt and rebuild with --docx-only to carry the edits into the Word file.

How the book is set (fonts, sizes, spacing, alignment, header and footer) comes from book_style.py, shared with the
PDF; this module only writes it as Word: chapter headings in Word's heading styles (so they show in the navigation
pane and become bookmarks in a PDF saved from Word), contents entries as links to bookmarks on their headings with
a dotted leader to the page number, the running header in each section's Word header and the page number in its
footer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from pdf_extractor.publishing.book_structure import HEADING, SUBHEADING, read_pages
from pdf_extractor.publishing.book_style import (BOLD, DEVANAGARI_FONT, FONT, ITALIC, LINE_SPACING, LIST_HANG_EM, MARGIN_PT, RUNNING,
                         SCALE, PagePlan, alignment, line_spacing, list_item_text, list_label, own_size,
                         paragraph_gap, plan_book, shown)
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.publishing.page_roles import LIST_ITEM, place_page

if TYPE_CHECKING:
    from docx.oxml.text.font import CT_RPr
    from docx.text.font import Font
    from docx.text.paragraph import Paragraph


@dataclass
class DocxResult:
    path: Path
    pages: int = 0
    text_pages: int = 0
    font_size: float = 0.0  # the book's text size in points
    shrunk_pages: list[int] = field(default_factory=list)  # pages set smaller to fit on one Word page


def docx_path(folder: Path, book_id: str) -> Path:
    return folder / f"{book_id}.docx"


def write_docx(folder: Path, book_id: str, sizes: dict[int, tuple[float, float]]) -> DocxResult:
    """Write `folder`/<book_id>.docx from `folder`/combined.txt. Raises PdfError on failure."""
    pages = read_pages(folder)
    try:
        plan = plan_book(pages, sizes)
        builder = _Builder(plan.font)
        for page in plan.pages:
            builder.add_page(page)
        result = DocxResult(path=docx_path(folder, book_id), pages=len(pages),
                            text_pages=sum(1 for text in pages.values() if text.strip()), font_size=plan.font,
                            shrunk_pages=plan.shrunk_pages)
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
        for part, text, italic in ((section.header, header, RUNNING in ITALIC), (section.footer, footer, False)):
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

    def add_page(self, page: PagePlan) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
        from docx.shared import Pt

        self._page_setup(page.size, page.header, page.footer)
        aligned = {"center": WD_ALIGN_PARAGRAPH.CENTER, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}
        # The roles only tell list items apart here: the Word file sets no first-line indents or italics.
        items = {id(item.para) for item in place_page(page.paras, False) if item.role == LIST_ITEM}
        for para in page.paras:
            style = {HEADING: "Heading 1", SUBHEADING: "Heading 2"}.get(para.kind)
            paragraph = self.document.add_paragraph(style=style)
            own = own_size(para, page.font)
            listed = id(para) in items
            if para.text:
                # python-docx turns each \n into a line break, so verses and lists keep their lines
                text = shown(para)
                if listed:  # a list item: label, tab, then the text, which the hanging indent lines up
                    text = f"{list_label(para)}\t{list_item_text(para)}"
                run = paragraph.add_run(f"{text}\t{para.page_ref}" if para.page_ref else text)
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
            fmt.line_spacing = Pt(own * line_spacing(para.text) * page.stretch)
            fmt.space_after = Pt(paragraph_gap(para, page.font) * page.stretch)
            fmt.keep_with_next = False  # headings: the page break is the book's, not Word's
            fmt.alignment = aligned.get(alignment(para))
            if listed:
                hang = Pt(own * LIST_HANG_EM)
                fmt.left_indent, fmt.first_line_indent = hang, -hang
                fmt.tab_stops.add_tab_stop(hang)
            if para.page_ref:
                fmt.tab_stops.add_tab_stop(Pt(page.size[0] - 2 * MARGIN_PT), WD_TAB_ALIGNMENT.RIGHT,
                                           WD_TAB_LEADER.DOTS)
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
