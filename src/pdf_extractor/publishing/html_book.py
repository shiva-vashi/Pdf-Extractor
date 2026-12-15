"""The book as one HTML file set like the printed book, built from its combined text. It needs no package.

    <output_dir>/<book_id>/<book_id>.html

Open it in any browser and print it (Ctrl+P, "Save as PDF") to get a PDF. The browser shapes Devanagari itself,
so conjuncts and vowel signs come out right without a shaping library. Each book page is a printed page of its
own at the source PDF's page size (CSS named pages), with its running header and page number, and the contents
entries link to their chapters.

How the book is set comes from book_style.py, the same plan as the Word file and the PDF.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.publishing.book_structure import ENTRY, HEADING, SUBHEADING, Para, read_pages
from pdf_extractor.publishing.book_style import (BOLD, DEVANAGARI_FONT, FONT, LINE_SPACING, LIST_HANG_EM, MARGIN_PT, RUNNING,
                                                 PagePlan, alignment, flows, line_spacing, list_item_text, list_label,
                                                 own_size, paragraph_gap, plan_book, shown)
from pdf_extractor.publishing.page_roles import (COLUMN_HEADS, INVOCATION, LIST_ITEM, PROSE, TRANSLATION,
                                                 TRANSLATION_NUMBER, TRANSLITERATION, VERSE_NUMBER, VERSE_TEXT, Placed,
                                                 continues, entry_columns, folio_side, has_verses_column, place_page)
from pdf_extractor.utilities.files import write_text

# Palatino for Latin and IAST; the browser takes Devanagari from the next font that has it.
_FONTS = (f'"{FONT}", Palatino, "Book Antiqua", "{DEVANAGARI_FONT}", "Noto Serif Devanagari", '
          '"Noto Sans Devanagari", serif')


@dataclass
class HtmlResult:
    path: Path
    pages: int = 0
    text_pages: int = 0
    font_size: float = 0.0  # the book's text size in points
    shrunk_pages: list[int] = field(default_factory=list)  # pages set smaller to fit on one printed page


def html_path(folder: Path, book_id: str) -> Path:
    return folder / f"{book_id}.html"


def write_html(folder: Path, book_id: str, sizes: dict[int, tuple[float, float]]) -> HtmlResult:
    """Write `folder`/<book_id>.html from `folder`/combined.txt. Raises PdfError on failure."""
    pages = read_pages(folder)
    try:
        plan = plan_book(pages, sizes)
        result = HtmlResult(path=html_path(folder, book_id), pages=len(pages),
                            text_pages=sum(1 for text in pages.values() if text.strip()), font_size=plan.font,
                            shrunk_pages=plan.shrunk_pages)
        page_sizes = sorted({page.size for page in plan.pages})
        verses_column = has_verses_column(para for page in plan.pages for para in page.paras)
        sections: list[str] = []
        continued = False
        for page in plan.pages:
            sections.append(_page(page, page_sizes.index(page.size), place_page(page.paras, continued),
                                  verses_column))
            continued = continues(page.paras)
        write_text(result.path, _document(book_id, page_sizes, "\n".join(sections)))
    except PdfError:
        raise
    except PermissionError as exc:
        raise PdfError(f"can't replace {book_id}.html: close it in any program that has it open and run again") from exc
    except Exception as exc:
        raise PdfError(f"couldn't write the HTML file for {book_id}: {type(exc).__name__}: {exc}") from exc
    return result


def _pt(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") + "pt"


def _fitted(value: float, spacing: bool = False) -> str:
    """A size the fit script can tighten: text by --fit, spacing by --fit and --gap."""
    return f"calc({_pt(value)} * var(--fit){' * var(--gap)' if spacing else ''})"


# The page sizes in the plan are estimates. In the browser, each page whose text runs past its bottom is tightened
# until it fits, before anything is printed: first its opened-up spacing back to normal, then its text, a step at a
# time, down to MIN_FIT. So every book page stays one printed page, measured with the fonts actually used.
MIN_FIT = 0.6
_FIT_SCRIPT = f"""
function fitPages() {{
  for (const page of document.querySelectorAll('section.page')) {{
    const main = page.querySelector('main');
    const over = () => main.scrollHeight > main.clientHeight + 0.5;
    const minGap = 1 / parseFloat(page.dataset.stretch || '1');
    let gap = 1, fit = 1;
    page.style.setProperty('--gap', 1); page.style.setProperty('--fit', 1);
    while (over() && gap > minGap) {{ gap = Math.max(minGap, gap - 0.02); page.style.setProperty('--gap', gap); }}
    while (over() && fit > {MIN_FIT}) {{ fit -= 0.02; page.style.setProperty('--fit', fit); }}
  }}
}}
document.fonts.ready.then(fitPages);
"""


def _document(book_id: str, page_sizes: list[tuple[float, float]], body: str) -> str:
    named_pages = "\n".join(f"@page s{i} {{ size: {_pt(w)} {_pt(h)}; margin: 0; }}\n"
                            f".s{i} {{ page: s{i}; width: {_pt(w)}; height: {_pt(h)}; }}"
                            for i, (w, h) in enumerate(page_sizes))
    margin = _pt(MARGIN_PT)
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{escape(book_id)}</title>
<style>
{named_pages}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: {_FONTS}; color: #000; background: #888; }}
.page {{ --fit: 1; --gap: 1; display: flex; flex-direction: column; padding: {_pt(MARGIN_PT / 2)} {margin}; margin: 16px auto;
        background: #fff; overflow: hidden; break-after: page; box-shadow: 0 2px 8px rgba(0, 0, 0, .4); }}
.page:last-of-type {{ break-after: auto; }}
/* header and footer sit in the top and bottom margins, so the text area is the page less two margins */
.margin {{ text-align: center; white-space: pre-line; height: {_pt(MARGIN_PT / 2)}; flex: none; }}
main {{ flex: 1; margin: {_pt(MARGIN_PT / 2)} 0; overflow: hidden; }}
p, h1, h2 {{ margin: 0; font-weight: normal; white-space: pre-line; overflow-wrap: anywhere; }}
.bold {{ font-weight: bold; }}
.indent {{ text-indent: 1.5em; }}
/* a list item: the label hangs in a gutter and every line of the text lines up after it */
.list_item {{ padding-left: {LIST_HANG_EM}em; text-indent: -{LIST_HANG_EM}em; }}
.list_item .label {{ display: inline-block; width: {LIST_HANG_EM}em; text-indent: 0; }}
.runs-on {{ text-align-last: justify; }}
/* contents: label, title, then a dotted leader, or the verses column when the book lists verses, then the page */
.row {{ display: grid; grid-template-columns: 2.2em auto 1fr 2.6em; column-gap: .4em; align-items: baseline;
        color: inherit; text-decoration: none; }}
.row.verses-grid {{ grid-template-columns: 2.2em 1fr 5.5em 2.6em; }}
.row .dots {{ align-self: end; margin-bottom: .3em; border-bottom: 1px dotted #000; min-width: 1em; }}
.row .ref {{ text-align: right; }}
.column_heads {{ font-weight: bold; }}
.hint {{ font: 14px sans-serif; text-align: center; padding: 8px; background: #ffd; }}
@media print {{
  body {{ background: none; }}
  .page {{ margin: 0; box-shadow: none; }}
  .hint {{ display: none; }}
}}
</style>
</head>
<body>
<div class="hint">To make a PDF: print this page (Ctrl+P), choose "Save as PDF", and keep the margins at Default.</div>
{body}
<script>{_FIT_SCRIPT}</script>
</body>
</html>
"""


def _page(page: PagePlan, size_index: int, placed: list[Placed], verses_column: bool) -> str:
    running = own_size(Para("", RUNNING), page.font)
    margin_style = f"font-size: {_pt(running)}; line-height: {_pt(running * LINE_SPACING)}"
    side = folio_side(page.footer, page.number)
    runs_on = continues(page.paras)
    paras = "\n".join(_para(item, page, verses_column, runs_on and index == len(placed) - 1)
                      for index, item in enumerate(placed))
    return (f'<section class="page s{size_index}" id="page-{page.number}" data-stretch="{page.stretch:.3f}" '
            f'style="font-size: {_pt(page.font)}">\n'
            f'<header class="margin running" style="{margin_style}">{escape(page.header)}</header>\n'
            f"<main>\n{paras}\n</main>\n"
            f'<footer class="margin folio" style="{margin_style}; text-align: {side}">{escape(page.footer)}</footer>\n'
            f"</section>")


_ALIGN = {INVOCATION: "center", VERSE_TEXT: "left", TRANSLITERATION: "left", TRANSLATION: "justify"}


def _para(item: Placed, page: PagePlan, verses_column: bool, runs_on: bool = False) -> str:
    para, role = item.para, item.role
    own = own_size(para, page.font)
    # --fit and --gap are 1 unless the page turns out taller than the estimate (see _FIT_SCRIPT)
    style = (f"font-size: {_fitted(own)}; line-height: {_fitted(own * line_spacing(para.text) * page.stretch, True)}; "
             f"margin-bottom: {_fitted(paragraph_gap(para, page.font) * page.stretch, True)}; "
             f"text-align: {_ALIGN.get(role, alignment(para))}")
    tag = {HEADING: "h1", SUBHEADING: "h2"}.get(para.kind, "p")
    # runs-on: the page's last paragraph carries on over the page, so its last line is justified like the others
    classes = [cls for cls, on in (("bold", para.kind in BOLD), ("indent", item.indent), (role, role != PROSE),
                                   ("runs-on", runs_on and flows(para))) if on]
    attrs = (f' id="{escape(para.anchor)}"' if para.anchor else "") + \
        (f' class="{" ".join(classes)}"' if classes else "") + f' style="{style}"'
    if para.kind == ENTRY:
        return f"<{tag}{attrs}>{_entry(para, verses_column)}</{tag}>"
    if role == COLUMN_HEADS:
        return f"<{tag}{attrs}>{_column_heads(para, verses_column)}</{tag}>"
    text = shown(para)
    if role == TRANSLITERATION and (match := VERSE_NUMBER.search(text)):
        body = f'<i>{escape(text[:match.start()])}</i> <span>{escape(match.group().strip())}</span>'
    elif role == TRANSLATION and (match := TRANSLATION_NUMBER.match(text)):
        body = f"{escape(match.group())}<i>{escape(text[match.end():])}</i>"
    elif role == TRANSLITERATION:
        body = f"<i>{escape(text)}</i>"
    elif role == LIST_ITEM:
        body = f'<span class="label">{escape(list_label(para))}</span>{escape(list_item_text(para))}'
    else:
        body = escape(text)
    if para.link:
        body = f'<a href="#{escape(para.link)}" style="color: inherit">{body}</a>'
    return f"<{tag}{attrs}>{body}</{tag}>"


def _entry(para: Para, verses_column: bool) -> str:
    """A contents entry as a row: label, title, verses (when the contents lists them), page; linked to its chapter."""
    cols = entry_columns(para, verses_column)
    cells = [f'<span class="label">{escape(cols.label)}</span>', f'<span class="title">{escape(cols.title)}</span>']
    if verses_column:
        cells.append(f'<span class="verses">{escape(cols.verses)}</span>')
    else:
        cells.append('<span class="dots"></span>')
    cells.append(f'<span class="ref">{escape(cols.page)}</span>')
    row = "".join(cells)
    grid = "row verses-grid" if verses_column else "row"
    if para.link:
        return f'<a class="{grid}" href="#{escape(para.link)}">{row}</a>'
    return f'<span class="{grid}">{row}</span>'


def _column_heads(para: Para, verses_column: bool) -> str:
    """The contents' column headings ("Sec. Verses Pages") over the label, verses and page columns."""
    words = para.text.split()
    slots = ["label", "verses", "ref"] if verses_column else ["label", "ref"]
    if len(words) != len(slots):
        return escape(para.text)
    cells = dict(zip(slots, words))
    order = ["label", "title", "verses", "ref"] if verses_column else ["label", "title", "dots", "ref"]
    row = "".join(f'<span class="{slot}">{escape(cells.get(slot, ""))}</span>' for slot in order)
    return f'<span class="row{" verses-grid" if verses_column else ""}">{row}</span>'
