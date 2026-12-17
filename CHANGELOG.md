# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- ActionHub, the shared task portal, can run the extractor: `task-manifest.json` lists the tasks `extract`,
  `rebuild-combined`, `rebuild-docx` and `rebuild-html` with their inputs, generated from `TASKS` in `tasks.py` by
  the new `--write-task-manifest` flag. Started by ActionHub, a run takes `ACTIONHUB_RUN_ID` as its run ID and
  writes progress events (one item per book) to `ACTIONHUB_EVENTS_FILE`; without it nothing changes. The contract
  is copied into `contract/actionhub/`, and `tests/test_actionhub_contract.py` checks it (new dev dependencies
  `jsonschema` and `rfc3339-validator`). See [CLI › ActionHub](docs/reference/cli.md#actionhub).
- Log event `book.finish` once a book and its outputs are done; `run.start` now carries `books` and `run.finish`
  carries `exit_code`. See [Logging](docs/operations/logging.md).
- `progress_log_percent` in `config.json` (5 by default): each book logs `book.progress` every that percent of its
  pages written, and when its last page is, with the time so far and, while OCR runs, an estimate of the time left.
  It goes to the console, `automation.log` and `events.jsonl`. `0` turns it off. It replaces `ocr.progress`, which
  was logged about every 5% of the OCR pages only. Add the key to any config of your own, since every key is
  required.
- OCR language files download themselves: the first time a run needs OCR, each `<language>.traineddata` missing
  from `ocr.tessdata_dir` is fetched from the official `tessdata_best` repository (logged as `ocr.download`).
  Nothing to set up by hand; offline, put the files there yourself. A folder named only by `TESSDATA_PREFIX` is
  never written to.
- `html.enabled` / `--html` / `--html-only`: each book as `<book_id>.html`, set from the same plan as the Word
  file, one printed page per book page. Print it from any browser (Save as PDF) to get the book's PDF, with
  correctly shaped Devanagari and no package at all.
  It follows the printed page: page numbers on the outer edge, verses with italic transliteration and
  translation, indented prose, the contents as a table with its verses column, and each page tightened in the
  browser until its text fits.

### Removed
- The app's own PDF writer (`pdf.enabled`, `--pdf`, `--no-pdf`, `--pdf-only`, `pdf.fonts_dir`, log events
  `pdf.done` / `pdf.fail`) and its dependencies fpdf2 and uharfbuzz (which has no Windows on ARM build). Print the
  HTML from a browser instead. A `pdf` section left in a config is ignored.

### Changed
- CI uses the organization's shared workflows ([shiva-vashi/shared-workflows](https://github.com/shiva-vashi/shared-workflows),
  pinned at `@v1`): Workflow Lint (actionlint), Dependency audit (pip-audit, report only), CodeQL, Dependency
  Review, Enforce Branch Rule, Version Bump, Dependabot Auto-Merge, Create Pull Request and Pull Request Body
  are new short callers. Build and Test stays in this repository, since the shared one installs every
  dependency on Ubuntu, checks formatting and runs strict mypy, which don't fit the Windows, dev-group-only run
  here; Scorecard stays too. Pull requests into `main` now also need `branch-rule / Source must be stage` and
  `version-bump / Version bumped`; `All tests` is still required on both branches. The version is now `1.0.0`
  (was `0.1.0`, the same as `main`), and the pull request template has the `## What and why` heading and the
  checks list the shared workflows fill in. See [CONTRIBUTING.md](CONTRIBUTING.md#workflows).
- `events.jsonl` now matches the index template shared by every app (Metrics-Nest), so the events can be indexed
  next to the others. Documents are nested ECS objects with unset fields left out; `event.duration` is in
  nanoseconds (it was milliseconds); `event.dataset`, `event.start` / `event.end`, `log.logger`, `host.name`,
  `service.version` (the git commit) and `app.schema` are new; failures carry `error.type`, `error.code`,
  `error.message` and `app.retryable`. The book ID moved from `app.book_id` to `trace.id`, the page from
  `app.page` to the first metadata slot, and `app.metadata` to the slots `app.metadataKey1Name/Value` …
  `app.metadataKey10Name/Value`. A copy of the template is in `tests/data`, and a test checks every field
  against it. See [Logging](docs/operations/logging.md).
- `run.end` is now `run.finish`, as in the other apps.
- `automation.log` and `events.jsonl` rotate at midnight and are kept for 90 days; they used to grow forever.
- A failure's error text is no longer repeated as an `error` detail; it is in `error.message`.
- `event.outcome` is only ever `success` or `failure`, the ECS values. `llm.fallback` is `failure` (still a
  WARNING) with `error.*`; `combine.gaps`, `book.no_text` and `page.no_text` are `success`. They used to be
  `fallback`.
- The environment is managed with [uv](https://docs.astral.sh/uv/) (install it once: `winget install astral-sh.uv`).
  Dependencies live in `pyproject.toml` (runtime under `[project] dependencies`, tools in the `dev` dependency
  group) and exact versions in `uv.lock`, at the same versions as before. `run.ps1` / `run.sh` run `uv run`,
  which creates or updates `.venv` itself; on Windows on ARM `run.ps1` asks uv for an x64 Python. CI installs
  with `uv sync --locked --only-group dev`, Dependabot updates `uv.lock`, and the VS Code **Set up environment**
  task runs `uv sync`. Removed: `requirements.txt`, `requirements-dev.txt`, `constraints.txt`,
  `scripts/freeze_constraints.py` and `scripts/setup-env.ps1` / `setup-env.sh` (use `uv sync`, `uv add`,
  `uv lock`; see [Environment](docs/guides/environment.md)).
- `config.json` keeps everything under `.output/` (gitignored) by default: `pdfs` (`input_dir`, was `null`), the
  books (`output_dir`, was `output/books`), `logs` (was `logs`) and `tessdata` (`ocr.tessdata_dir`, was `null`).
- Python 3.14 or newer is required (was 3.11). `setup-env` rebuilds a `.venv` made with an older Python; mypy
  and ruff check against 3.14.
- Windows on ARM: `setup-env.ps1` (and so `run.ps1` / `run.bat`) builds `.venv` from an x64 Python, which
  Windows runs under emulation, because PyMuPDF and tesserocr publish no Windows ARM64 builds. It finds one
  through `py`, and rebuilds an existing ARM64 `.venv`. See [Environment](docs/guides/environment.md#windows-on-arm).
- The code is now the `pdf_extractor` package under `src/`, in layered folders (`cli`, `services`, `pipeline`,
  `storage`, `publishing`, `config`, ...); the project root keeps only `main.py`, config, scripts and docs.
  `main.py` only reads the command line and calls `tasks.py`, which holds the two tasks (extract, rebuild
  outputs) and wires their dependencies. The combined text, Word file and HTML are pluggable `BookOutput` steps.
  `python main.py` and the run scripts work as before; `python -m pdf_extractor` works with `src` on the path.
  Behavior, output and log events are unchanged. See [docs/architecture/overview.md](docs/architecture/overview.md).
- `pytest.ini`, `mypy.ini`, `ruff.toml` and `.coveragerc` are merged into `pyproject.toml`.
- `.vscode/tasks.json` adds tasks for setup, running, tests, coverage, lint, type check and "Check all".
- Page files are written to a `pages` folder inside each book folder (`<book_id>/pages/page-0001.json`), so
  the book folder holds only `manifest.json`, `combined.txt` and the `.docx`. Move the page files of books
  extracted before this into `pages/` to use `--combine-only` or `--docx-only` on them.
- Pages left without any text are reported once per book as `book.no_text` (was `book.no_text_layer`), and
  per page at debug level as `page.no_text`. The console summary line now reads "N from the text layer, N by OCR,
  N without text".
- Much faster on dense digital PDFs: a 100-page test book went from about 2 minutes to 2.5 seconds. Identical candidate texts no longer run `difflib`, and each pair of
  candidates is compared once per page instead of three times (score and conflict check share the result).
  pdfplumber reads long books in parallel page ranges, using the new `workers` setting (0 = one per CPU core).
  The script check uses one compiled regex instead of a per-character range scan.
- Page files store each distinct text once: a candidate identical to the winner has `"text": null` and
  `"same_as_winner": true` (new field). Output for a typical page is about a quarter of its former size.
- Pages without a text layer are logged at debug level, with one `book.no_text_layer` warning per book that lists
  the pages as ranges, instead of a warning per page.
- PDFs in a folder are found by extension in any case (`.PDF` too) and sorted ignoring case, the same on
  Windows, Linux and macOS.
- Config paths expand `~` as well as environment variables.
- `constraints.txt` pins exact versions of every dependency (`scripts/freeze_constraints.py` regenerates it).
- CI runs on Windows with Python 3.14 (Ubuntu and macOS are in the workflow, commented out). The
  required check is now `All tests`.
- `run.ps1` and `scripts/setup-env.ps1` also work in PowerShell 7 on Linux and macOS.

### Fixed
- OCR moved the hanging labels of a list ((a), (b), ... or 1., 2., ...) and the page number into the middle of
  the page, away from their items, or dropped them. Such a
  page, recognised from its text or from Tesseract's layout, is now read again as a single column, and that
  reading is kept when more items start with their label or fewer labels stand alone. Other pages read as before.
- List items in the Word file and HTML are set as in print: the label hangs in a gutter and the item's lines,
  justified, line up after it (new paragraph role `list_item`). A page's only "17. ..." paragraph stays a verse's
  translation. A transliteration whose last line OCR set apart is still followed by its translation, and a
  paragraph with one line twice as long (a hyphenated word joined over the line end) still flows as prose.
- A run crashed, skipping the remaining books, when a book name outside the console code page (Devanagari, for
  example) was printed while output was redirected (Task Scheduler, `> file`). The console is now UTF-8.
- Two PDFs that map to the same book folder (`My Book.pdf` and `My_Book.pdf`, or names differing only in case)
  silently overwrote each other. The run now stops with a usage error naming them.
- Dependencies raised to their latest releases: pymupdf 2.2, pdfplumber 0.11.11, pypdf 7.3.1; dev tools pytest 9.2
  (`<10`), pytest-cov 7.1 (`<8`), coverage 7.18, ruff 0.17.6, mypy 2.4.1. CI uses `actions/checkout@v7` and
  `actions/setup-python@v7`.
- The `main` and `stage` rulesets now let organization admins push directly; everyone else still needs a pull
  request (`CONTRIBUTING.md`).

### Added
- `book_style.py`: how a book is set (fonts, sizes, spacing, alignment, header and footer, each page's size),
  shared by the Word file and the HTML. Moved out of `docx_book.py` without changing the Word file.
- The Word file is set like a printed book. Contents entries link to their chapters, with dotted leaders to
  right-aligned page numbers. Chapter headings are bold and centred in Word's Heading 1 style (Heading 2 for
  lettered sub-entries), so they show in the navigation pane and become PDF bookmarks. Prose is justified (its
  lines joined so Word wraps it); verses and lists keep their lines; Devanagari verses and verse ranges are
  centred. Each book page is a Word section, with its running header (the chapter title) in the Word header and
  its printed page number in the footer. Pages fill like print: the book's text size can now go up to 11 pt (all
  but 5% of pages must fit, was 2%), and a well-filled page's line spacing opens up to fill the page. Found from
  the text by the new `book_structure.py`, for any book with a contents page; on the test book all 82 contents
  entries link to their headings, pages are about 90% full, and the page count still matches the PDF.
- Optional Word file: `<book_id>/<book_id>.docx`, `combined.txt` as editable text with one Word page per book
  page at the PDF's page size, so page numbers match the PDF. Palatino Linotype for English and IAST, Nirmala UI
  for Devanagari; one font size per book, with the rare overfull page set smaller so no page spills onto the next.
  Turned on by `docx.enabled` (off by default; turns the combined text on too) or `--docx`, off for one run with
  `--no-docx`; `--docx-only` rebuilds it from the existing `combined.txt`, keeping edits made to it. New
  dependency `python-docx` (MIT), installed in `.venv`. Log events `docx.done`, `docx.fail`.
- Optional combined text: `<book_id>/combined.txt`, the whole book with a `--- page N ---` marker before each
  page's text (`(no text)`, `(missing)` or `(unreadable)` where there is none). Turned on by `combine.enabled`
  (off by default) or `--combine`, off for one run with `--no-combine`. `--combine-only` rebuilds it from existing
  page files without extracting or running OCR. Log events `combine.done`, `combine.gaps`, `combine.fail`.
- VS Code workspace files: `.vscode/settings.json` (the `.venv` interpreter and pytest in the Testing panel),
  `extensions.json` (Python, Python Debugger, Ruff) and `launch.json` (debug the current test file, run `main.py`).
- OCR for pages without a text layer (scanned books). Tesseract runs inside `.venv` through the new `tesserocr`
  package, so nothing is installed system-wide; only the language files live outside (`ocr.tessdata_dir`). The
  default languages `Latin+Devanagari` read English, IAST diacritics and Devanagari verses. OCR text becomes the
  page's winner (`method: ocr`, flag `ocr`, `winner.score` = mean confidence); blank pages get `ocr_no_text`.
  Pages are OCR'd in parallel across `workers` processes, each page file is written as soon as its page is read,
  and progress is logged (`ocr.start`, `ocr.progress`). New `ocr` config section, manifest fields `ocr_pages`,
  `no_text_pages` and `ocr`, log events `ocr.pages` and `ocr.fail`, and the guide `docs/guides/ocr.md`.
- `run.sh` and `scripts/setup-env.sh` for Linux and macOS.
- `input_dir` setting: the folder of PDFs to read when the command line names none, so `.\run.ps1` with no
  path processes every PDF in it. `null` in `config.json`; set it per machine in `config.local.json`. A path
  given on the command line still wins. No path and no `input_dir` is a usage error (exit code 2).
- Bug and feature issue forms with blank issues turned off (vulnerabilities go through the organization's
  security policy, private reporting through GitHub security advisories), and an OpenSSF Scorecard workflow (`scorecard.yml`, weekly and on pushes to `main`,
  results in code scanning). README shows build, Scorecard and license badges.
- Dependabot sends all weekly version updates (pip and GitHub Actions) as one grouped pull request to `stage`,
  instead of one pull request per package.
- GitHub repository setup: MIT `LICENSE`, `CONTRIBUTING.md` (the `stage` → `main` flow and the branch
  rulesets), `.gitattributes`, `CODEOWNERS`, a pull request template and Dependabot (pip and Actions, targeting
  `stage`).
- `run.ps1` and `run.bat`: run the app in the project's `.venv`, creating or updating it first, and pass all
  arguments to `main.py`.
- `scripts/setup-env.ps1`: creates or repairs `.venv` (Python 3.11+) and reinstalls packages only when the
  requirement files change (`-Dev`, `-Force`, `-Recreate`, `-Python`). Documented in `docs/guides/environment.md`.
- Phase 1 of the PDF text extractor, in the Project-Rudra layout.
- Three text-layer extractors (PyMuPDF, pdfplumber, pypdf), each reading every page of a book. Their libraries are
  imported lazily, so the code and tests run without them.
- Normalization and explicit scoring per page: script validity, completeness and agreement, with weights in
  `config.json` (0.40 / 0.30 / 0.30). The highest score wins; ties go to the earlier extractor.
- No-text-layer detection: a page with fewer non-whitespace characters than `min_text_chars` is flagged and its
  OCR is deferred.
- Optional LLM chooser (Ollama, local, off by default). The model picks a candidate ID only. Any failure, or an
  unknown ID, falls back to the top score. `llm.only_on_conflict` (default true) limits calls to pages where the
  extractors disagree.
- One JSON file per page and a manifest per book, written to `output/books/<book_id>/`.
- Structured logging: `automation.log` and `events.jsonl` under `logs/`, with a run ID on every event.
- Unit tests that fake the extractors and the LLM (stdlib `unittest`, runnable with `pytest`), ruff and mypy
  configuration, and a CI workflow (runs on pushes and pull requests to `main` and `stage`).
