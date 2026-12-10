# Logging

> [Docs](../INDEX.md) › Operations › Logging · Last updated: 2026-12-10

Every run gets a run ID (`YYYYMMDD-HHMMSS-xxxx`). Every event carries it, plus the book ID and page where they apply.

| File | Contents |
|---|---|
| `<log_dir>/automation.log` | One readable line per event. |
| `<log_dir>/events.jsonl` | One JSON document per event, with Elastic Common Schema field names (`event.action`, `event.outcome`, `event.duration`, `log.level`, `error.stack_trace`) and `app.run_id`, `app.book_id`, `app.page`, `app.metadata`. |

The console shows INFO and up (WARNING and up with `-q`, DEBUG with `-v`).

## Events

| Action | Level | When |
|---|---|---|
| `run.start`, `run.end` | info | Start and end of a run. |
| `run.usage`, `run.crash` | error | Bad usage or config, or an unexpected crash. |
| `book.start`, `book.done` | info | Start and end of a book, with counts. `book.done` is `failure` if any page failed. |
| `book.fail`, `book.crash` | error | A book couldn't be processed. |
| `book.page_count` | warning | Extractors returned different page counts. |
| `extract.pages` | info | One extractor read the book, with duration, pages and characters. |
| `extract.fail` | error | One extractor failed. Its traceback is logged when the error wasn't expected. |
| `page.decided` | info | The winner and method for a page. |
| `ocr.download` | info | A missing OCR language file was downloaded into `ocr.tessdata_dir`, with its size, URL and duration. Once per file, on the first run that needs it. |
| `ocr.start` | info | OCR begins on a book's pages without a text layer, with their count. |
| `ocr.progress` | info | About every 5% of the pages (at least every 20): pages done, time so far and an estimate of the time left. |
| `ocr.pages` | info | OCR finished a book, with duration, engine and languages. |
| `combine.done` | info | A book's `combined.txt` was written, with page counts and its path. |
| `combine.gaps` | warning | Some pages had no page file or an unreadable one; they are marked `(missing)` or `(unreadable)` in the combined text. |
| `combine.fail` | error | `combined.txt` couldn't be written (no page files, disk error). The run exits with 1. |
| `docx.done` | info | The Word file was written, with duration, page counts, the book's font size, the pages set smaller to fit (`smaller_text_pages`), size in MB and its path. |
| `docx.fail` | error | The Word file couldn't be written (no `combined.txt`, the file is open in Word, disk full). The run exits with 1. |
| `html.done` | info | The HTML was written, with duration, pages, the book's font size, the pages set smaller to fit (`smaller_text_pages`), size in MB and its path. |
| `html.fail` | error | The HTML couldn't be written (no `combined.txt`, the file locked, disk full). The run exits with 1; the Word file, if on, is still written. |
| `ocr.fail` | error | OCR couldn't run or stopped part way (a language file missing or failing to download, engine error). Pages already read keep their text; the rest stay without text (`ocr_deferred`); the book carries on. |
| `book.no_text` | warning | Once per book: how many pages have no text even after OCR (or with OCR off), with their numbers as ranges such as `1-3, 7`. |
| `page.no_text` | debug | A page left without text. Debug, so a scanned book doesn't print a warning per page. |
| `page.fail` | error | A page couldn't be decided or written. Logged with its traceback. |
| `llm.choose` | info | An LLM choice, with duration. |
| `llm.fallback` | warning | The LLM failed or chose an unknown ID, and the top score was kept. |
| `llm.disabled` | info | The LLM is off for this run. |

Nothing is silently dropped: a failure is always logged, and then the run carries on where it can.
