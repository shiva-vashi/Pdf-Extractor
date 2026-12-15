"""What each paragraph is on the printed page, beyond its structural kind, and where the page number sits: the
conventions of a printed book, read from the text alone so they work for any book that follows them.

- The page number sits on the outer edge: right on odd (recto) pages, left on even (verso) pages.
- A verse commentary sets each verse as the Devanagari verse, its transliteration (italic, ending with its number,
  "(13)") and its translation ("13." then the meaning in italic), followed by the commentary.
- Prose paragraphs start with a first-line indent, except the first one after a heading or a verse block, and a
  paragraph at the top of a page that continues the previous page (its last sentence ran on, or the paragraph
  starts in lower case).
- A one-line Devanagari invocation ("॥ ॐ ॥") is centred.
- Contents entries are a table: section label, title, the verses it covers (when the book lists them), page.

book_structure.py finds the structure; this module only names the roles; the writers decide how a role looks.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from pdf_extractor.publishing.book_structure import BODY, ENTRY, VERSE, Para
from pdf_extractor.publishing.book_style import flows, list_label

# Roles
PROSE = "prose"
INVOCATION = "invocation"
VERSE_TEXT = "verse"
TRANSLITERATION = "transliteration"
TRANSLATION = "translation"
LIST_ITEM = "list_item"  # a prose paragraph that starts with a label: "(1) ...", "2. ...", "(a) ..."
COLUMN_HEADS = "column_heads"
OTHER = "other"

INVOCATION_CHARS = 25  # a Devanagari line this short is an invocation, not a verse
_IAST = re.compile("[āīūṛṝḷḹṅñṭḍṇśṣḥṃṁĀĪŪṚṜḶṄÑṬḌṆŚṢḤṂṀ]")
VERSE_NUMBER = re.compile(r"\s*\(\d{1,4}(?:\s*[-–]\s*\d{1,4})?\)\s*$")  # "(13)" or "(117-119)" at the end
TRANSLATION_NUMBER = re.compile(r"^\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?\.\s+")  # "13. " or "117-119. " at the start
_SENTENCE_END = re.compile(r"[.!?:;)\]\"'”’]\s*$")
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
_LABEL = re.compile(r"^\s*(\(\w{1,3}\)|\w{1,3}[.)])\s+")
_NUMBER_LABEL = re.compile(r"\d{1,2}\.")  # "17.": how a verse's translation is numbered, and some lists' items
_VERSES = re.compile(r"\s+(\d{1,4}(?:\s*[-–]\s*\d{1,4})?)$")
VERSES_SHARE = 0.6  # the contents has a verses column when at least this share of its entries end with verses


def printed_number(folio: str) -> int | None:
    """The page number printed at the foot of a page, arabic or roman; None when it's neither."""
    text = folio.strip().lower()
    if text.isdigit():
        return int(text)
    if not text or any(ch not in _ROMAN for ch in text):
        return None
    total = 0
    for ch, nxt in zip(text, [*text[1:], ""]):
        value = _ROMAN[ch]
        total += -value if nxt and _ROMAN[nxt] > value else value
    return total


def folio_side(folio: str, pdf_page: int) -> str:
    """"right" for a recto (odd) page, "left" for a verso (even) page: by its printed number when it has one, else
    by its place in the PDF."""
    number = printed_number(folio)
    return "right" if (number if number is not None else pdf_page) % 2 else "left"


def _latin(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and sum(1 for ch in letters if ch < "ऀ" or ch > "ॿ") * 2 > len(letters)


def role_of(para: Para, previous: str) -> str:
    """The paragraph's role, given the role of the paragraph before it on the page (OTHER at the top)."""
    if para.kind == VERSE:
        lines = [line for line in para.text.split("\n") if line.strip()]
        return INVOCATION if len(lines) == 1 and len(lines[0].strip()) <= INVOCATION_CHARS else VERSE_TEXT
    if para.kind != BODY:
        return OTHER
    if previous == VERSE_TEXT and _latin(para.text) and (VERSE_NUMBER.search(para.text) or _IAST.search(para.text)):
        return TRANSLITERATION
    if previous == TRANSLITERATION and TRANSLATION_NUMBER.match(para.text):
        return TRANSLATION
    # The transliteration's last line, set apart by a blank line in the OCR text: it ends with the verse number.
    if previous == TRANSLITERATION and _latin(para.text) and VERSE_NUMBER.search(para.text):
        return TRANSLITERATION
    if list_label(para):
        return LIST_ITEM
    return PROSE


def ends_sentence(para: Para) -> bool:
    return bool(_SENTENCE_END.search(para.text))


def _lower_start(para: Para) -> bool:
    """A paragraph that starts in the middle of a sentence ("which is to tread ...") carries on from the page before."""
    first = next((ch for ch in para.text if ch.isalpha()), "")
    return first.islower()


@dataclass(frozen=True)
class Placed:
    para: Para
    role: str
    indent: bool  # a first-line indent


def place_page(paras: list[Para], continued: bool) -> list[Placed]:
    """Each paragraph of a page with its role and indent. `continued`: the previous page's last paragraph was prose
    that didn't end its sentence, so this page's first paragraph carries on from it."""
    roles: list[str] = []
    for para in paras:
        roles.append(role_of(para, roles[-1] if roles else OTHER))
    # A page's only "17. ..." item is a verse's translation whose verse the page doesn't show (it is on the page
    # before, or OCR garbled its transliteration), not a list: a numbered list has several items.
    numbered = [i for i, para in enumerate(paras) if roles[i] == LIST_ITEM
                and _NUMBER_LABEL.fullmatch(list_label(para))]
    if len(numbered) == 1:
        roles[numbered[0]] = PROSE
    placed: list[Placed] = []
    previous = OTHER
    for index, (para, role) in enumerate(zip(paras, roles)):
        follows_prose = previous in (PROSE, LIST_ITEM) if index else not (continued or _lower_start(para))
        indent = role == PROSE and flows(para) and follows_prose
        placed.append(Placed(para, role, indent))
        previous = role
    return _with_column_heads(placed)


def continues(paras: list[Para]) -> bool:
    """True when a page's last paragraph is prose that runs on to the next page."""
    body = [para for para in paras if para.kind == BODY]
    return bool(body) and body[-1] is paras[-1] and not ends_sentence(body[-1])


def _with_column_heads(placed: list[Placed]) -> list[Placed]:
    """The short line of headings ("Sec. Verses Pages") just above a page's first contents entry."""
    for index, item in enumerate(placed[:-1]):
        nxt = placed[index + 1].para
        words = item.para.text.split()
        if nxt.kind == ENTRY and item.para.kind == BODY and "\n" not in item.para.text.strip() \
                and 2 <= len(words) <= 4 and not any(ch.isdigit() for ch in item.para.text):
            placed[index] = Placed(item.para, COLUMN_HEADS, False)
    return placed


@dataclass(frozen=True)
class EntryColumns:
    label: str  # "13." or "(a)"; empty for an unnumbered entry
    title: str
    verses: str  # "51 - 55"; empty when the contents has no verses column
    page: str


def has_verses_column(entries: Iterable[Para]) -> bool:
    """Most of the contents' entries end with the verses they cover ("Means of Wisdom 8 - 13")."""
    listed = [para for para in entries if para.kind == ENTRY and para.page_ref]
    return bool(listed) and sum(1 for para in listed if _VERSES.search(para.text)) >= VERSES_SHARE * len(listed)


def entry_columns(para: Para, verses_column: bool) -> EntryColumns:
    text = para.text.strip()
    label = ""
    if match := _LABEL.match(text):
        label, text = match.group(1), text[match.end():]
    verses = ""
    if verses_column and (match := _VERSES.search(text)):
        verses, text = match.group(1), text[:match.start()]
    return EntryColumns(label, text.strip(), verses, para.page_ref)

