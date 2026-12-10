# Output format

> [Docs](../INDEX.md) › Reference › Output format · Last updated: 2026-12-10

Written to `<output_dir>/<book_id>/`:

- `pages/page-0001.json`, `pages/page-0002.json`, … one per page in the `pages` folder, numbered from 1 and
  zero-padded to four digits.
- `manifest.json`: one per book, summarizing the run.
- `combined.txt`: the whole book as one UTF-8 text file, only when `combine.enabled` or `--combine` is on (or
  rebuilt with `--combine-only`). See [Combined text](#combined-text).
- `<book_id>.docx`: `combined.txt` as an editable Word file, one Word page per book page, only when
  `docx.enabled` or `--docx` is on (or rebuilt with `--docx-only`). See [Word file](#word-file).
- `<book_id>.html`: `combined.txt` set the same way as one HTML page, to print to PDF from any browser, only when
  `html.enabled` or `--html` is on (or rebuilt with `--html-only`). See [HTML](#html).
- `<book_id>.pdf`: `combined.txt` set the same way as a PDF, with contents links and chapter bookmarks, only
  when `pdf.enabled` or `--pdf` is on (or rebuilt with `--pdf-only`). See [PDF](#pdf).

## Page file

```json
{
  "book_id": "gita",
  "source_pdf": "gita.pdf",
  "page": 42,
  "has_text_layer": true,
  "method": "score",
  "conflict": false,
  "winner": { "id": "pymupdf", "library": "pymupdf", "score": 0.9731, "text": "…" },
  "candidates": [
    {
      "id": "pymupdf",
      "library": "pymupdf",
      "text": null,
      "same_as_winner": true,
      "score": 0.9731,
      "components": { "script_validity": 1.0, "completeness": 1.0, "agreement": 0.9120 }
    }
  ],
  "llm": null,
  "flags": []
}
```

| Field | Meaning |
|---|---|
| `has_text_layer` | `false` when the page has no usable text layer. Its text, if any, then came from OCR (`method: ocr`); `winner` is `null` when OCR found none either. |
| `method` | `score` (the top score won), `llm` (the LLM's choice won), `ocr` (no text layer; the OCR text won), or `no_text_layer` (no text at all). |
| `conflict` | `true` when the extractors disagree beyond the threshold. |
| `llm` | `null` when the LLM wasn't asked. Otherwise `provider`, `model`, `choice` (the ID, or `null`) and `fallback_reason` (empty when the choice was used). |
| `flags` | Any of `no_text_layer`, `ocr` (read by OCR), `ocr_no_text` (OCR found too little: blank page), `ocr_deferred` (OCR off or failed), `extractors_disagree`. |

Each candidate has `same_as_winner`. When it is `true` the candidate's `text` is `null`: its text is exactly the winner's, so it is stored once, in `winner.text`. A candidate that differs keeps its own normalized text, so a reviewer can compare what each library produced. On pages without a text layer every candidate keeps its (empty) text.

## Combined text

Each page's `winner.text`, in page order, exactly as in the page file (nothing removed: running headers and
page numbers stay). A marker line before each page traces any passage back to its `pages/page-NNNN.json`:

```text
--- page 1 ---
VIVEKACŪDĀMANI

--- page 2 (no text) ---

--- page 3 ---
तृप्तिः प्रहर्षः परमात्मनिष्ठा …
```

| Marker | Meaning |
|---|---|
| `--- page N ---` | The page's text follows. |
| `--- page N (no text) ---` | The page has no winner: blank, or no text even by OCR. |
| `--- page N (missing) ---` | The manifest counts the page but its file wasn't written (see `failed_pages`). |
| `--- page N (unreadable) ---` | The page file exists but isn't valid JSON or has no text field. |

It is rebuilt from the page files every time, so edits made to page files show up after `--combine-only`.

## Word file

An editable Word copy of `combined.txt`, laid out page per page: each book page starts a new Word page at the
PDF's page size, so Word's page numbers match the PDF's. The `--- page N ---` marker lines are dropped and blank
lines start new paragraphs.

It is set like a printed book. `publishing/book_structure.py` reads the structure from the text, for any book, and
`publishing/book_style.py` decides how it looks; the [PDF](#pdf) uses the same two, so both are set alike:

- **Contents:** the page that says "Contents" near its top, and the pages after it that are mostly entries such
  as `3. Unique Graces in Life 3 8`. Each entry is a link to its chapter (Ctrl+click in Word, a plain click in a
  PDF saved from Word), with a dotted leader to its right-aligned page number. An entry without a page number
  (a part with lettered sub-entries) points where the next entry does.
- **Chapter headings:** an entry's printed page number is turned into a PDF page through the page numbers printed
  at the foot of the pages (the page printed with that number, else the book's usual offset). Its heading is the
  line near the top of that page, or one page either side, that reads like the entry: one line or two, accents
  and punctuation ignored. Headings are bold, centred and a little larger, in Word's Heading 1 style (Heading 2
  for lettered sub-entries such as `(a) Annamaya kośa`), so they show in Word's navigation pane and become
  bookmarks in a PDF saved from Word. A verse range under a heading, such as `(117-119)`, is centred too. If a
  heading isn't found, its entry links to the top of its page; if the page can't be placed, the entry has no link.
- **Body:** prose is justified. A prose paragraph's lines (full lines of at least 40 characters, none much shorter
  than the rest) are joined with spaces and Word wraps them; the scans have no words split over lines. Lists,
  short lines (a title page) and transliterated verses ending in their number, such as `(117)`, keep their line
  breaks and stay left-aligned. Devanagari verses are centred.
- **Running headers and page numbers:** a page's first line is its running header when it starts at least three
  pages (the book's title) or reads like a contents entry (the chapter's title). A last line that is just a number
  (`184`, `xii`) is the page number. Each book page is a Word section of its own, so the running header goes in
  that page's Word header (small, italic, centred) and the page number in its footer (small, centred), exactly as
  printed; a page without them has an empty header or footer.
- A book without a contents page gets the body, running header and page number styling, and no headings or links.

- **Fonts:** scanned PDFs carry no fonts, so the text uses Palatino Linotype (close to most printed books, and it
  has the IAST marks) and Nirmala UI for Devanagari. Both ship with Windows.
- **Size:** one size for the whole book, the largest of 11, 10.5, 10, 9.5, 9, 8.5 or 8 pt at which all but 5% of
  the pages fit on one Word page. Those few pages are set smaller on their own (logged as `smaller_text_pages`), so
  no page runs onto the next and shifts the rest. Headings count at their larger size; prose counts with room for
  word wrapping; the header and footer take no room from the text.
- **Spacing:** line spacing is fixed, a little wider for Devanagari. A page whose text fills at least half the page
  has its line spacing and paragraph gaps opened up (by at most 1.35 times) so the text fills the page as in print,
  instead of stopping half way. A shorter page, such as a chapter's last, keeps the normal spacing.
- **Edits:** fix OCR mistakes in `combined.txt`, then run `--docx-only`: it keeps your edited `combined.txt` and
  rebuilds only the Word file. Edits made in Word itself are lost when the file is rebuilt.
- **Close it first:** Windows can't replace a `.docx` that is open in Word; the run says so and leaves the old file.

## HTML

The same book as one HTML file, set from the same plan as the [Word file](#word-file) and the [PDF](#pdf): one
printed page per book page at the source PDF's page size (CSS named pages), the same fonts and sizes, headings bold
and centred, prose justified, the running header at the top and the page number at the foot of each page. It needs
no package.

- **To make a PDF:** open it in any browser, print (Ctrl+P), choose **Save as PDF** and keep the margins at
  **Default**. The browser shapes Devanagari itself, so conjuncts and vowel signs come out right without
  uharfbuzz; this is the easy route on machines where uharfbuzz won't install (Windows on ARM).
- **Set like the printed page** (`publishing/page_roles.py`), from the text alone, for any book that follows
  these conventions:
  - the running header centred at the top; the page number at the foot on the outer edge (right on odd pages,
    left on even ones, by the printed number);
  - a verse as the Devanagari verse (left), its transliteration in italic with its number upright ("(13)"), and
    its translation ("13." then the meaning in italic, justified); a one-line invocation ("॥ ॐ ॥") centred;
  - prose justified with a first-line indent, except the first paragraph after a heading or verse block and a
    paragraph that continues from the page before (the page before ran on, or it starts in lower case); a
    paragraph that runs on to the next page has its last line justified too;
  - the contents as a table: section label, title, the verses it covers (when the book lists them, with the
    column headings above), and the page, each entry linked to its chapter. Without a verses column the title
    has a dotted leader to the page.
- **Measured in the browser:** the page sizes in the plan are estimates; when the file opens, a page whose text
  runs past its bottom is tightened (its opened-up spacing first, then its text) until it fits, so every book
  page stays one printed page. Chapters are `<h1>`/`<h2>` headings; whether they become PDF bookmarks depends on
  the browser.
- **Fonts:** Palatino Linotype, then Nirmala UI or Noto Serif/Sans Devanagari for Devanagari, from the fonts
  installed on the machine that opens the file; nothing is embedded.
- **Close it first:** a file another program has locked can't be replaced; the run says so.

## PDF

The same book as a PDF, drawn by the app itself with fpdf2 (in `.venv`; nothing else to install). It is built
from `combined.txt` with the same structure and style as the [Word file](#word-file): one PDF page per book page
at the source PDF's page size, the same fonts and sizes, headings bold and centred, prose justified, verses
centred, the running header at the top of each page and the page number at its foot. It doesn't need the Word
file: `pdf.enabled` alone writes `combined.txt` and the PDF.

- **Links and bookmarks:** each contents entry is a link to its chapter (a plain click), with a dotted leader to
  its page number. Chapters are bookmarks in the PDF's outline, with lettered sub-entries under their chapter.
- **Measured, not estimated:** fpdf2 measures every line with the real font. A page whose text would run past
  the bottom is set smaller (half a point at a time); a page's spacing is opened up to fill it from its real
  height. So the PDF keeps one page per book page and fills its pages more evenly than the Word file.
- **Devanagari** is shaped with HarfBuzz (uharfbuzz), so conjuncts and vowel signs come out right. Devanagari in
  any paragraph uses Nirmala UI as a fallback font; the app works around an fpdf2 2.9.0 bug that left the fallback
  font active for the next line, which turned the Latin text after a verse into garbage.
- **Fonts:** read from Windows' font folder: `pala.ttf`, `palab.ttf`, `palai.ttf` (Palatino Linotype) and
  `Nirmala.ttc` (Nirmala UI), embedded as subsets. On another system, or for fonts installed elsewhere, set
  `pdf.fonts_dir` to a folder with those files; a missing file fails the PDF with its name.
- **Speed:** about 35 seconds for a 750-page book.
- **Close it first:** a PDF open in a viewer that locks it (Acrobat does) can't be replaced; the run says so.

## Manifest

```json
{
  "book_id": "gita",
  "source_pdf": "gita.pdf",
  "run_id": "20261209-101500-a1b2",
  "written_at": "2026-12-09T10:15:02+00:00",
  "pages": 120,
  "text_layer_pages": 118,
  "no_text_layer_pages": [3, 77],
  "ocr_pages": 1,
  "no_text_pages": [77],
  "failed_pages": [],
  "failed_extractors": [],
  "extractors": ["pymupdf", "pdfplumber", "pypdf"],
  "scoring_weights": { "script_validity": 0.4, "completeness": 0.3, "agreement": 0.3 },
  "ocr": { "enabled": true, "engine": "tesseract", "languages": "Latin+Devanagari", "dpi": 300, "mean_confidence": 0.93 },
  "llm": { "enabled": false, "provider": null, "model": null, "choices": 0, "fallbacks": 0 }
}
```

An OCR page's winner (and its candidate, last in `candidates`) has `id` and `library` `tesseract`, and `score`
and `components.ocr_confidence` hold Tesseract's mean word confidence from 0 to 1.

`no_text_layer_pages` lists every page without a text layer; `ocr_pages` counts those OCR read; `no_text_pages`
lists the pages left without any text.

A page whose file could not be written is listed in `failed_pages`, and the run exits with code 1.
