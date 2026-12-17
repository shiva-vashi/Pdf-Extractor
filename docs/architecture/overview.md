# Architecture overview

> [Docs](../INDEX.md) › Architecture · Last updated: 2026-12-17

```text
main.py                     launcher: puts src/ on the path and calls pdf_extractor.main
pyproject.toml              project metadata and tool settings (pytest, coverage, mypy, ruff)
src/pdf_extractor/
  main.py                   entry point: arguments, settings, logging, then tasks.run_task(); no processing
  __main__.py               python -m pdf_extractor
  tasks.py                  the tasks (ExtractBooksTask, RebuildOutputsTask), the one place they are wired, and
                            TASKS, their declarations for ActionHub's task-manifest.json
  cli/                      arguments.py (parser, config overrides, RunRequest), console.py (UTF-8, summary lines)
  services/                 inputs.py (PDFs to read, usage checks), book_outputs.py (combined/docx/pdf outputs),
                            reporting.py (Reporter protocol), exit_codes.py, actionhub.py (task manifest and
                            ActionHub progress events)
  config/                   settings.py: config.json + config.local.json, validated into Settings
  pipeline/                 one book: book.py (process_book), extraction.py, decision.py, ocr_runner.py,
                            manifest.py, summary.py
  extractors/               pymupdf, pdfplumber, pypdf (lazy imports) and the registry
  scoring/                  normalize.py, score.py (components, winner, pairwise agreement)
  ocr/                      tesseract.py (tesserocr, parallel page ranges), __init__.py (factory)
  llm/                      ollama.py (HTTP, stdlib only), __init__.py (factory, fallback)
  storage/                  layout.py (book folder, page and manifest paths and writes), combine.py (combined.txt)
  publishing/               book_structure.py (contents, headings, running headers, page numbers),
                            book_style.py (how the book is set, shared by both outputs),
                            docx_book.py (.docx from the plan), html_book.py (.html from the plan,
                            printed to PDF by any browser), page_roles.py (printed-page conventions: verse,
                            transliteration, translation, list items, indents, outer-edge page numbers,
                            contents columns)
  core/                     events.py (LogContext, ECS JSON), types.py, protocols.py, exceptions.py
  utilities/                files.py (safe names, JSON read, atomic writes), text.py (page ranges, char counts)
tests/                      unit tests and shared fakes (support.py)
```

## Layers

Dependencies point one way: `main` → `cli` → `tasks` → `services` → `pipeline` / `publishing` / `storage` →
`core` / `utilities`. `main.py` only reads the command line and hands a `RunRequest` to `tasks.run_task()`.
Tasks receive their extractors, OCR engine, LLM chooser, outputs and reporter through their constructors, and
`tasks.create_task()` is the only place the concrete ones are built. A new whole-book format is a new class with
`write(book)` in `services/book_outputs.py`, added to the output list; no task changes.

## Flow

1. `main.py` loads settings and configures logging; `tasks.run_task` collects the PDFs (`services/inputs.py`).
   Two PDFs that would share a book folder stop the run before anything is written.
2. `ExtractBooksTask` runs each book: `pipeline.process_book` runs every extractor over the whole PDF. Extractors
   that fail are logged and skipped. If none succeeds, the book fails. pdfplumber, the slow one, splits a long
   book into page ranges read by `workers` processes in parallel.
3. For each page: normalize, score, check the text layer, check for a conflict and optionally ask the LLM.
4. Pages that need no OCR are written. The pages without a text layer are then OCR'd across `workers`
   processes (each loads the models once), and each `pages/page-NNNN.json` is written as soon as its page is read. The
   book's progress is logged every `progress_log_percent` percent of its pages written (`book.progress`). OCR text that clears `min_text_chars` becomes the page's winner (`method: ocr`).
5. The manifest is written, and the book summary is logged and printed.
6. When `combine.enabled` (or `--combine`) is on, `combined.txt` is rebuilt from the page files on disk, not
   from memory, so `--combine-only` produces the same file without extracting again.
7. When `docx.enabled` (or `--docx`) is on, `combined.txt` is split back into pages and written into
   `<book_id>.docx`, one Word page per book page at the PDF's page sizes. `--docx-only` does this alone from the
   existing `combined.txt`, so edits made to it carry over.
8. `book_structure` finds what each paragraph is, `book_style.plan_book` sets each page, and `docx_book` and
   `html_book` only write that plan in their format, so a style change reaches both.
9. When `html.enabled` (or `--html`) is on, the same plan is written as `<book_id>.html`, which a browser prints
   to PDF, shaping Devanagari itself (`--html-only` alone). The app has no PDF writer of its own.
10. `--combine-only`, `--docx-only` and `--html-only` run `RebuildOutputsTask` instead of steps 2-5: the same
    outputs, from the files an earlier run wrote.

## Seams

- `core.protocols.Extractor`: anything with a `name` and `extract_pages(pdf_path)`. Tests use fakes.
- `core.protocols.OcrEngine`: anything that returns text and confidence for given pages. Tesseract is the only one.
- `core.protocols.LlmChooser`: any provider that returns a candidate ID. Ollama is the only one built.
- `services.book_outputs.BookOutput`: a whole-book file written after the pages (`write(book) -> bool`).
- `services.reporting.Reporter`: what the user is told after each step; `cli.console.ConsoleReporter` prints it.
- `tasks.Task`: anything with `run(pdfs) -> ExitCode`.

## Decisions

- The LLM only picks an ID. It never writes text. OCR is a recognition engine, not a language model: it reads
  the page image and does not rephrase.
- Extractors are imported lazily, so the tests and the CLI's argument handling work without the PDF libraries.
- No LLM client package: Ollama is called over HTTP with the standard library.
- Page files are written atomically (temporary file, then rename).
