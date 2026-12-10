# Architecture overview

> [Docs](../INDEX.md) › Architecture · Last updated: 2026-12-10

```text
main.py            CLI: arguments, logging setup, run loop, exit codes
config.py          config.json + config.local.json, validated into Settings
pipeline.py        per book: run extractors, decide each page, write files
extractors/        pymupdf, pdfplumber, pypdf (lazy imports) and the registry
scoring/           normalize.py, score.py (components, winner, pairwise agreement)
ocr/               tesseract.py (tesserocr, parallel page ranges), __init__.py (factory)
llm/               ollama.py (HTTP, stdlib only), __init__.py (factory, fallback)
output.py          page and manifest paths and writes
combine.py         combined.txt rebuilt from a book's page files
book_structure.py  contents, chapter headings, running headers and page numbers found in combined.txt
book_style.py      how the book is set, shared by both outputs: fonts, sizes, spacing, alignment, header/footer
docx_book.py       .docx from the shared plan: sections, Word headings, bookmarks and links
pdf_book.py        .pdf from the shared plan, drawn with fpdf2 (HarfBuzz shaping), lines measured exactly
core/              events.py (LogContext, ECS JSON), types.py, protocols.py, exceptions.py
utilities/files.py safe names, JSON read, atomic JSON write
```

## Flow

1. `main.py` loads settings, configures logging, and collects PDFs. Two PDFs that would share a book folder stop
   the run before anything is written.
2. For each book, `pipeline.process_book` runs every extractor over the whole PDF. Extractors that fail are logged
   and skipped. If none succeeds, the book fails. pdfplumber, the slow one, splits a long book into page ranges
   read by `workers` processes in parallel.
3. For each page: normalize, score, check the text layer, check for a conflict and optionally ask the LLM.
4. Pages that need no OCR are written. The pages without a text layer are then OCR'd across `workers`
   processes (each loads the models once), and each `pages/page-NNNN.json` is written as soon as its page is read, with
   progress logged. OCR text that clears `min_text_chars` becomes the page's winner (`method: ocr`).
5. The manifest is written, and the book summary is logged and printed.
6. When `combine.enabled` (or `--combine`) is on, `combined.txt` is rebuilt from the page files on disk, not
   from memory, so `--combine-only` produces the same file without extracting again.
7. When `docx.enabled` (or `--docx`) is on, `combined.txt` is split back into pages and written into
   `<book_id>.docx`, one Word page per book page at the PDF's page sizes. `--docx-only` does this alone from the
   existing `combined.txt`, so edits made to it carry over.
8. When `pdf.enabled` (or `--pdf`) is on, the same plan is drawn as `<book_id>.pdf` (`--pdf-only` alone).
   `book_structure` finds what each paragraph is, `book_style.plan_book` sets each page, and `docx_book` and
   `pdf_book` only write that plan in their format, so a style change reaches both.

## Seams

- `core.protocols.Extractor`: anything with a `name` and `extract_pages(pdf_path)`. Tests use fakes.
- `core.protocols.OcrEngine`: anything that returns text and confidence for given pages. Tesseract is the only one.
- `core.protocols.LlmChooser`: any provider that returns a candidate ID. Ollama is the only one built.

## Decisions

- The LLM only picks an ID. It never writes text. OCR is a recognition engine, not a language model: it reads
  the page image and does not rephrase.
- Extractors are imported lazily, so the tests and the CLI's argument handling work without the PDF libraries.
- No LLM client package: Ollama is called over HTTP with the standard library.
- Page files are written atomically (temporary file, then rename).
