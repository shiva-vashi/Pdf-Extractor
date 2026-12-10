# Configuration

> [Docs](../INDEX.md) › Reference › Configuration · Last updated: 2026-12-10

`config.json` holds the defaults and is committed. `config.local.json` (gitignored) holds machine paths and is read on
top of it: it may override any key, one at a time. Every key in `config.json` is required.

```json
{
  "input_dir": null,
  "output_dir": "output/books",
  "log_dir": "logs",
  "min_text_chars": 20,
  "workers": 0,
  "extractors": { "enabled": ["pymupdf", "pdfplumber", "pypdf"] },
  "scoring": {
    "weights": { "script_validity": 0.40, "completeness": 0.30, "agreement": 0.30 },
    "conflict_threshold": 0.95
  },
  "llm": {
    "enabled": false,
    "provider": "ollama",
    "host": "http://localhost:11434",
    "model": "qwen3:14b",
    "timeout_seconds": 120,
    "only_on_conflict": true
  }
}
```

| Key | Meaning |
|---|---|
| `input_dir` | The folder of PDFs to read when the command line names none (every `*.pdf` directly in it). `null` in `config.json`, so set it in `config.local.json`. Relative paths are relative to the project root. |
| `output_dir` | Where page JSON goes, one folder per book. Relative paths are relative to the project root. The folder is gitignored. |
| `log_dir` | Where `automation.log` and `events.jsonl` go. |
| `workers` | How many processes pdfplumber, the slowest extractor, may use for one book: the book is split into page ranges read in parallel. `0` means one per CPU core; `1` turns it off. Books shorter than 8 pages per worker use fewer. |
| `min_text_chars` | A page with fewer non-whitespace characters than this has no text layer. |
| `extractors.enabled` | Which extractors run, in tie-break order. Known names: `pymupdf`, `pdfplumber`, `pypdf`. No duplicates. |
| `scoring.weights` | Weights for `script_validity`, `completeness` and `agreement`. They must be 0 or more and not all 0. They are normalized to sum to 1. |
| `scoring.conflict_threshold` | From 0 to 1. Below this pairwise similarity the page counts as a conflict. |
| `llm.enabled` | Off by default. |
| `llm.provider` | Only `ollama`. |
| `llm.host`, `llm.model` | The Ollama server and the model name. |
| `llm.timeout_seconds` | How long one request may take. |
| `llm.only_on_conflict` | `true`: ask only when the extractors disagree. `false`: ask on every page that has two or more non-empty candidates. |

Paths may use environment variables (`%USERPROFILE%` or `$HOME`) and `~` for the home folder.

Invalid values stop the run with exit code 2 and a message naming the key.

`config.local.example.json` shows the local override format:

```json
{
  "input_dir": "D:/Books/pdfs",
  "output_dir": "D:/Books/extracted/books",
  "log_dir": "D:/Books/extracted/logs"
}
```
