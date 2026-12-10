# CLI

> [Docs](../INDEX.md) › Reference › CLI · Last updated: 2026-12-10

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
| `--html-only` | Extract nothing: only rebuild the `.html` from the book's `combined.txt`, keeping any edits made to it (it is made first if missing). Combines with the other `-only` flags. |
| `--pdf` / `--no-pdf` | Write, or don't write, each book's `<book_id>.pdf` (built from `combined.txt`, which is then written too), overriding `pdf.enabled`. |
| `--pdf-only` | Extract nothing: only rebuild the `.pdf` from the book's `combined.txt`, keeping any edits made to it (it is made first if missing). Combines with `--docx-only` and `--combine-only`. |
| `--combine-only` | Extract nothing: only rebuild `combined.txt` from the page files an earlier run wrote. Takes the same PDFs (or `input_dir`) and `--book-id` to find the book folders; a book with no page files fails the run (exit 1). Takes seconds, so use it after editing page files by hand. |
| `-v` | Debug messages on the console. The log files always get everything. |
| `-q` | The console shows only warnings and errors. |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every page of every book was written. |
| 1 | At least one book couldn't be read, or at least one page failed. The rest still ran. |
| 2 | Usage or configuration error: bad config, no PDFs found, a missing path, no `PATH` and no `input_dir`, two PDFs that would share a book folder (`My Book.pdf` and `My_Book.pdf`, or `Gita.pdf` and `gita.pdf`), or `--book-id` with several PDFs. Nothing was processed. |

The console prints one summary line per book, for example
`gita: 120 pages, 118 from the text layer, 1 by OCR, 1 without text, 0 failed -> output\books\gita`.
With the combined text, the Word file, the HTML or the PDF on, more lines follow:
`gita: combined text, 119 of 120 pages with text, 1 marked without -> output\books\gita\combined.txt`
`gita: Word file, 120 pages, 119 with text, 9.5 pt, 2 set smaller to fit -> output\books\gita\gita.docx`
`gita: HTML, 120 pages, 9.5 pt, 2 set smaller to fit -> output\books\gita\gita.html (print it from a browser to make a PDF)`
`gita: PDF, 120 pages, 9.5 pt, 1 set smaller to fit, 18 contents links, 18 bookmarks -> output\books\gita\gita.pdf`.

The console is written as UTF-8, so book names in any script print correctly even when the output is redirected
to a file or captured by Task Scheduler.
