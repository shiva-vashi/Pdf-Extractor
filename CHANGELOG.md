# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed
- Dependencies raised to their latest releases: pymupdf 2.2, pdfplumber 0.11.11, pypdf 7.3.1; dev tools pytest 9.2
  (`<10`), pytest-cov 7.1 (`<8`), coverage 7.18, ruff 0.17.6, mypy 2.4.1. CI uses `actions/checkout@v7` and
  `actions/setup-python@v7`.
- The `main` and `stage` rulesets now let organization admins push directly; everyone else still needs a pull
  request (`CONTRIBUTING.md`).

### Added
- `input_dir` setting: the folder of PDFs to read when the command line names none, so `.\run.ps1` with no
  path processes every PDF in it. `null` in `config.json`; set it per machine in `config.local.json`. A path
  given on the command line still wins. No path and no `input_dir` is a usage error (exit code 2).
- `SECURITY.md` (private reporting through GitHub security advisories), bug and feature issue forms with
  blank issues turned off, and an OpenSSF Scorecard workflow (`scorecard.yml`, weekly and on pushes to `main`,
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
