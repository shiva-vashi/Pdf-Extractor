# Logging

> [Docs](../INDEX.md) › Operations › Logging · Last updated: 2026-12-17

Every run gets a run ID (`YYYYMMDD-HHMMSS-xxxx`). Every event carries it, plus the book and page where they apply.

| File | Contents |
|---|---|
| `<log_dir>/automation.log` | One readable line per event, with the run ID, `book_id=` and `page=`. |
| `<log_dir>/events.jsonl` | One **Elastic Common Schema (ECS)** JSON document per event, laid out to match the index template shared by every app (Metrics-Nest's `elasticsearch/index-template.json`). |

Both files rotate at midnight and are kept for **90 days**. The console shows INFO and up (WARNING and up with `-q`, DEBUG with `-v`).

## The IDs

| Field | Scope | Example |
|---|---|---|
| `app.run_id` | One run | `20261215-101500-a1b2` |
| `trace.id` | One book: its book ID, the same on every run, so one book can be followed across runs | `bhagavad-gita` |
| `app.metadataKey1Name` = `page`, `app.metadataKey1Value` | One page. Always the first metadata slot on events about a page | `42` |

To find one page: `trace.id : "bhagavad-gita" and app.metadataKey1Name : "page" and app.metadataKey1Value : "42"`.

## Fields

The template maps only the fields below (it is `dynamic: false`), so a field it doesn't list can't be searched or charted. Fields that aren't set are left out of the document. A copy of the template is in [`tests/data/index-template.json`](../../tests/data/index-template.json), and a test fails if an event writes a field it doesn't map. When the template changes in Metrics-Nest, copy it there again; when an event needs a new field, add its mapping in Metrics-Nest first.

| Field | Notes |
|---|---|
| `@timestamp` | When the event was written, local time with its offset |
| `message` | Up to 2 KB |
| `log.level`, `log.logger` | `debug`, `info`, `warning`, `error`; the module that logged it (`pdf_extractor.pipeline.book`) |
| `ecs.version`, `service.name`, `service.version`, `host.name` | `8.11.0`; `Pdf-Extractor`; the git commit (`git describe --always --dirty`); the machine |
| `event.kind`, `event.dataset` | `event`; the kind of work: `run` (`run.*`), `item` (`book.*`), `method` (`page.*`, `extract.*`, `ocr.*`, `combine.*`, `docx.*`, `html.*`), `llm` (`llm.*`), `log` or `error` (a plain log line) |
| `event.action` | The event name, from [the table below](#events) |
| `event.outcome` | `success` or `failure`, the only values used: every ERROR is `failure`, and so is a failure that was handled (`llm.fallback`, at WARNING). A step that finished with something missing (`combine.gaps`, `book.no_text`, `page.no_text`) is `success`; its details say what is missing. Left out when the event has none |
| `event.start`, `event.end`, `event.duration` | For timed events. The duration is in **nanoseconds**; the Kibana data view shows it in milliseconds |
| `error.type`, `error.code`, `error.message`, `error.stack_trace` | On failures. `error.code` is a stable group (below). The stack trace (up to 16 KB) is only there for errors that weren't expected |
| `app.schema` | `1` |
| `app.retryable` | On failures: whether the next run may succeed without a change (a timeout, a file open in another program) |
| `app.metadataKey1Name` … `app.metadataKey10Name`, `app.metadataKey1Value` … `app.metadataKey10Value` | The event's details, in order: `page` first on page events, then the fields listed with each event. Values are strings; numbers stay plain digits, so `…Value.num` can sum and average them |
| `app.metadataDropped` | How many details didn't fit in the 10 slots |

### Error codes (`error.code`)

`config`, `usage`, `pdf` (a PDF can't be read, OCR language files missing, no `combined.txt`), `llm_unreachable`, `timeout`, `connection`, `not_found`, `permission_denied` (often a file open in Word), `io`, `dependency_missing`, `interrupted`, `unknown`. An error that wraps another (a download that failed inside OCR) takes the code of the one it wraps when that says more.

## Events

| Action | Level | When |
|---|---|---|
| `run.start`, `run.finish` | info | Start and end of a run. The task's `run.start` carries `books`, the number of PDFs; `run.finish` carries `exit_code`. Started by ActionHub, the run ID is `ACTIONHUB_RUN_ID` ([CLI › ActionHub](../reference/cli.md#actionhub)). |
| `run.usage`, `run.crash` | error | Bad usage or config, or an unexpected crash. |
| `book.start`, `book.done` | info | Start and end of a book, with counts. `book.done` is `failure` if any page failed. |
| `book.fail`, `book.crash` | error | A book couldn't be processed. |
| `book.finish` | info | A book is over, its whole-book outputs included (`book.done` comes before them), in extraction and rebuild runs alike. Outcome `success` or `failure`, with `source_pdf`. |
| `book.page_count` | warning | Extractors returned different page counts. |
| `extract.pages` | info | One extractor read the book, with duration, pages and characters. |
| `extract.fail` | error | One extractor failed. Its traceback is logged when the error wasn't expected. |
| `page.decided` | info | The winner and method for a page. |
| `ocr.download` | info | A missing OCR language file was downloaded into `ocr.tessdata_dir`, with its size, URL and duration. Once per file, on the first run that needs it. |
| `ocr.start` | info | OCR begins on a book's pages without a text layer, with their count. |
| `book.progress` | info | Every `progress_log_percent` percent of a book's pages written (5% by default; `0` turns it off), and when its last page is: `Gita: 40 of 200 pages (20%), 95s, about 380s left`. Details `done`, `pages`, `percent`, `elapsed_seconds`, and `eta_seconds` while OCR runs (before OCR, the pages from the text layer are written almost at once, so their rate says nothing about the time left). |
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
| `llm.fallback` | warning | The LLM failed or chose an unknown ID, and the top score was kept. Outcome `failure`, with `error.*` (`llm_unreachable`, `timeout`, or `unknown` for an unknown ID); a crash in the provider is logged at error. |
| `llm.disabled` | info | The LLM is off for this run. |

Nothing is silently dropped: a failure is always logged, and then the run carries on where it can.
