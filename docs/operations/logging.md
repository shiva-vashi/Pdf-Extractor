# Logging

> [Docs](../INDEX.md) › Operations › Logging · Last updated: 2026-12-09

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
| `page.no_text_layer` | warning | A page without a text layer (OCR deferred). |
| `page.fail` | error | A page couldn't be decided or written. Logged with its traceback. |
| `llm.choose` | info | An LLM choice, with duration. |
| `llm.fallback` | warning | The LLM failed or chose an unknown ID, and the top score was kept. |
| `llm.disabled` | info | The LLM is off for this run. |

Nothing is silently dropped: a failure is always logged, and then the run carries on where it can.
