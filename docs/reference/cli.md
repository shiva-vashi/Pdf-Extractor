# CLI

> [Docs](../INDEX.md) › Reference › CLI · Last updated: 2026-12-17

Run it through `.\run.ps1` or `run.bat` (Windows) or `./run.sh` (Linux, macOS), which take the same arguments and use the project's `.venv`
([Environment and running](../guides/environment.md)).

```text
python main.py [PATH ...] [--out DIR] [--log-dir DIR] [--config FILE] [--book-id ID]
                    [--llm | --no-llm] [-v] [-q]
```

| Argument | Meaning |
|---|---|
| `PATH` | A PDF file, or a folder: every `.pdf` file directly in it (not recursive; the extension in any case, so `.PDF` too), sorted by name ignoring case, the same on every OS. Optional: with no `PATH`, the run reads `input_dir` from the config ([Configuration](configuration.md)). A `PATH` on the command line always wins. |
| `--out DIR` | Output folder. Default: `output_dir` in config. |
| `--log-dir DIR` | Log folder. Default: `log_dir` in config. |
| `--config FILE` | A config file to use instead of `config.json`. `config.local.json` is still read from the project root. |
| `--book-id ID` | Folder name for the book. Only for exactly one PDF. Default: the file name without extension, spaces as `_`. |
| `--llm` / `--no-llm` | Turn the LLM chooser on or off for this run, overriding `llm.enabled`. |
| `--combine` / `--no-combine` | Write, or don't write, each book's `combined.txt` at the end of the book, overriding `combine.enabled`. |
| `--docx` / `--no-docx` | Write, or don't write, each book's `<book_id>.docx` (built from `combined.txt`, which is then written too), overriding `docx.enabled`. |
| `--docx-only` | Extract nothing: only rebuild the `.docx` from the book's `combined.txt`, keeping any edits made to it (it is made first if missing). With `--combine-only` as well, `combined.txt` is rebuilt from the page files first. |
| `--html` / `--no-html` | Write, or don't write, each book's `<book_id>.html` (built from `combined.txt`, which is then written too; print it from a browser to make a PDF), overriding `html.enabled`. |
| `--html-only` | Extract nothing: only rebuild the `.html` from the book's `combined.txt`, keeping any edits made to it (it is made first if missing). Combines with `--docx-only` and `--combine-only`. |
| `--combine-only` | Extract nothing: only rebuild `combined.txt` from the page files an earlier run wrote. Takes the same PDFs (or `input_dir`) and `--book-id` to find the book folders; a book with no page files fails the run (exit 1). Takes seconds, so use it after editing page files by hand. |
| `-v` | Debug messages on the console. The log files always get everything. |
| `-q` | The console shows only warnings and errors. |
| `--write-task-manifest` | Rewrite `task-manifest.json` ([ActionHub](#actionhub)) and exit; extracts nothing and logs nothing. |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every page of every book was written. |
| 1 | At least one book couldn't be read, or at least one page failed. The rest still ran. |
| 2 | Usage or configuration error: bad config, no PDFs found, a missing path, no `PATH` and no `input_dir`, two PDFs that would share a book folder (`My Book.pdf` and `My_Book.pdf`, or `Gita.pdf` and `gita.pdf`), or `--book-id` with several PDFs. Nothing was processed. |

The console prints one summary line per book, for example
`gita: 120 pages, 118 from the text layer, 1 by OCR, 1 without text, 0 failed -> output\books\gita`.
With the combined text, the Word file or the HTML on, more lines follow:
`gita: combined text, 119 of 120 pages with text, 1 marked without -> output\books\gita\combined.txt`
`gita: Word file, 120 pages, 119 with text, 9.5 pt, 2 set smaller to fit -> output\books\gita\gita.docx`
`gita: HTML, 120 pages, 9.5 pt, 2 set smaller to fit -> output\books\gita\gita.html (print it from a browser to make a PDF)`

The console is written as UTF-8, so book names in any script print correctly even when the output is redirected
to a file or captured by Task Scheduler.

## ActionHub

[ActionHub](https://github.com/shiva-vashi/Project-ActionHub), the shared task portal on this machine, runs the
extractor through this command line. It follows ActionHub's task contract (version 1), a copy of which is in
[`contract/actionhub/`](../../contract/actionhub/README.md).

- **`task-manifest.json`** at the project root lists the four tasks ActionHub can run, the arguments that select
  each one, and its inputs (type, required or optional, default, description):

  | Task | Runs | Inputs |
  |---|---|---|
  | `extract` | `main.py [PATH]` | `path`, `book_id`, `out`, `log_dir`, `config`, and the switches `llm` / `no_llm`, `combine` / `no_combine`, `docx` / `no_docx`, `html` / `no_html` |
  | `rebuild-combined` | `main.py --combine-only [PATH]` | `path`, `book_id`, `out`, `log_dir`, `config` |
  | `rebuild-docx` | `main.py --docx-only [PATH]` | the same, and `rebuild_combined` (`--combine-only`) |
  | `rebuild-html` | `main.py --html-only [PATH]` | the same, and `rebuild_combined` (`--combine-only`) |

  Every task is `exclusive`: they all write into the same output folder, so ActionHub runs one at a time. `path`
  takes one PDF or one folder. Exit codes map to `0` succeeded, `1` failed, `2` invalid_input.

  The manifest is generated from `TASKS` in [`tasks.py`](../../src/pdf_extractor/tasks.py), never edited by hand.
  After changing a task, its inputs or a flag, rewrite it:

  ```powershell
  uv run python main.py --write-task-manifest
  ```

  A test fails while the committed file is out of date.
- **Progress events.** ActionHub starts a run with `ACTIONHUB_RUN_ID` and `ACTIONHUB_EVENTS_FILE`. The run uses
  `ACTIONHUB_RUN_ID` as its run ID (`app.run_id` in the logs), and appends one JSON event per line to
  `ACTIONHUB_EVENTS_FILE`, mapped from its own [log events](../operations/logging.md#events) by
  [`services/actionhub.py`](../../src/pdf_extractor/services/actionhub.py). Each book is one item:

  | The run's event | ActionHub event |
  |---|---|
  | `run.start` (the first) | `run.started`; the task's `run.start` sets the total from its `books` |
  | `book.start` | `item.started`, with the book ID and the PDF's file name |
  | `book.finish` | `item.finished` (`succeeded` or `failed`, with the book's last error), then `run.progress` |
  | `book.progress` | `log` (info) |
  | Any other warning or error | `log` |
  | `run.finish` | `run.finished`, with the outcome of its `exit_code` |

  Without `ACTIONHUB_EVENTS_FILE`, nothing is written. A config error found before logging starts writes no
  events; the exit code (2) still tells ActionHub. A failed write doesn't stop the run.
- **Contract tests:** `uv run python -m pytest tests/test_actionhub_contract.py` checks the manifest, that every
  task's command line parses, and the events. They need the `dev` group (`jsonschema`, `rfc3339-validator`).
