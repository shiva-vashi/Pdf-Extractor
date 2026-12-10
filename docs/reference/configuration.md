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
  "ocr": {
    "enabled": true,
    "languages": "Latin+Devanagari",
    "tessdata_dir": null,
    "dpi": 300,
    "iast_fixes": true
  },
  "combine": {
    "enabled": false
  },
  "docx": {
    "enabled": false
  },
  "html": {
    "enabled": false
  },
  "pdf": {
    "enabled": false,
    "fonts_dir": null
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
| `ocr.enabled` | Read pages without a text layer by OCR. On by default. |
| `ocr.languages` | Tesseract models joined with `+`. `Latin` covers English and IAST diacritics, `Devanagari` covers Sanskrit and Hindi. Each needs `<name>.traineddata` in `tessdata_dir`. |
| `ocr.tessdata_dir` | Folder with the language files. `null` uses the `TESSDATA_PREFIX` environment variable; set it per machine in `config.local.json`. |
| `ocr.dpi` | Resolution the page is rendered at for OCR, 72 to 1200. 300 suits printed books. |
| `ocr.iast_fixes` | Map look-alike letters Tesseract confuses with IAST (ş ņ ţ ḑ ļ ŗ) to the IAST dot-below letters (ṣ ṇ ṭ ḍ ḷ ṛ). |
| `combine.enabled` | Write `<book_id>/combined.txt`, the whole book with page markers, at the end of each book. Off by default; `--combine` / `--no-combine` override it for one run. |
| `docx.enabled` | Write `<book_id>/<book_id>.docx`, `combined.txt` as an editable Word file with one Word page per book page, at the end of each book. Turns the combined text on too. Off by default; `--docx` / `--no-docx` override it for one run. |
| `html.enabled` | Write `<book_id>/<book_id>.html`, `combined.txt` set like the Word file as one HTML page that any browser prints to PDF (no package needed), at the end of each book. Turns the combined text on too. Off by default; `--html` / `--no-html` override it for one run. |
| `pdf.enabled` | Write `<book_id>/<book_id>.pdf`, `combined.txt` set as a PDF like the Word file, with contents links and chapter bookmarks, at the end of each book. Turns the combined text on too; doesn't need `docx.enabled`. Off by default; `--pdf` / `--no-pdf` override it for one run. |
| `pdf.fonts_dir` | Folder with the PDF's font files (`pala.ttf`, `palab.ttf`, `palai.ttf`, `Nirmala.ttc`), relative to the project root or absolute. `null`: Windows' font folder (`%WINDIR%\Fonts`). |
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
