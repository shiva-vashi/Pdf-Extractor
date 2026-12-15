# Pdf Extractor

[![Build and Test](https://github.com/shiva-vashi/Pdf-Extractor/actions/workflows/build-and-test.yml/badge.svg?branch=main)](https://github.com/shiva-vashi/Pdf-Extractor/actions/workflows/build-and-test.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/shiva-vashi/Pdf-Extractor/badge)](https://scorecard.dev/viewer/?uri=github.com/shiva-vashi/Pdf-Extractor)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Extracts the text layer of PDF books, one JSON file per page. Every enabled extractor reads each page, the
candidates are normalized and scored, and the highest-scoring one wins. An optional local LLM (Ollama) can choose
among the candidates; it never rewrites text.

Optionally, each book is also written as one combined text file, an editable Word file, and an HTML file set
like the printed book with linked contents, which any browser prints to PDF (`combine`, `docx` and `html` in the
config).

Pages without a text layer (scanned books) are read with OCR: Tesseract, bundled in `.venv` through `tesserocr`, with
English/IAST (`Latin`) and Sanskrit (`Devanagari`) models. The language files are downloaded into
`.output/tessdata` the first time OCR needs them; see [OCR](docs/guides/ocr.md).

> Last updated: 2026-12-11

## Quick start

Install [uv](https://docs.astral.sh/uv/) once (`winget install astral-sh.uv`). `run.ps1` (or `run.bat` from cmd or
Task Scheduler) runs the app with uv in the project's own `.venv`. uv creates the environment on first use and
updates packages only when `uv.lock` changes, so use it for every run:

```powershell
.\run.ps1                                          # every PDF in input_dir (set in config.local.json)
.\run.ps1 "D:\Books\gita.pdf" --out D:\Books\extracted
.\run.ps1 "D:\Books" --llm                         # a folder of PDFs, with the Ollama chooser on
./run.sh ~/Books                                   # Linux, macOS
```

To prepare or repair the environment on its own, see [docs/guides/environment.md](docs/guides/environment.md):

```powershell
uv sync                                            # runtime packages plus pytest, ruff, mypy
uv run pytest tests
```

Tests need no PDF libraries and no LLM server.

## Documentation

Start at [docs/INDEX.md](docs/INDEX.md). The scoring rules are in [docs/reference/scoring.md](docs/reference/scoring.md).

## Contributing

Work goes to `stage` through pull requests, and `stage` is promoted to `main`. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## Security

Report vulnerabilities privately; see the organization's
[security policy](https://github.com/shiva-vashi/.github/blob/main/SECURITY.md).

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
