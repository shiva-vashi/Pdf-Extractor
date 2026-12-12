# OCR for scanned books

> [Docs](../INDEX.md) › Guides › OCR · Last updated: 2026-12-11

A scanned book has no text layer: each page is a picture of text. Those pages are rendered as images and read by
Tesseract OCR. Pages that do have a text layer never go to OCR.

## What is installed, and where

| Piece | Where | Notes |
|---|---|---|
| Tesseract engine | `.venv`, inside the `tesserocr` package | Installed by uv (`run.ps1`, `uv sync`) with the other packages. Nothing in Program Files, no PATH change, no admin rights. Rebuilding or deleting `.venv` removes it. |
| Language files (`*.traineddata`) | `ocr.tessdata_dir`, `.output/tessdata` by default | Plain data files, not installed. Downloaded on first use; too large for git (`.output` is gitignored). |

## Language files

Nothing to do by hand. The first time a run needs OCR, each language in `ocr.languages` without its
`<name>.traineddata` in `ocr.tessdata_dir` is downloaded there from the official
[tessdata_best](https://github.com/tesseract-ocr/tessdata_best) repository, logged as `ocr.download`. Later runs
use the files already there. Script models, whose names start with a capital (`Latin`, `Devanagari`), come from its
`script/` folder; language models (`eng`, `san`) from the top. The defaults are about 125 MB.

- A run whose books all have a text layer downloads nothing.
- A failed download (no network, a proxy, an unknown language name) is logged as `ocr.fail` naming the file and its
  URL; those pages stay without text, and the next run tries again. Nothing half-written is left behind.
- Offline, put the files in `tessdata_dir` yourself, from the same URLs:

```powershell
$t = ".output\tessdata"; New-Item -ItemType Directory -Force $t | Out-Null
Invoke-WebRequest https://github.com/tesseract-ocr/tessdata_best/raw/main/script/Latin.traineddata -OutFile "$t\Latin.traineddata"
Invoke-WebRequest https://github.com/tesseract-ocr/tessdata_best/raw/main/script/Devanagari.traineddata -OutFile "$t\Devanagari.traineddata"
```

To keep them elsewhere, set the folder in `config.local.json`:

```json
{ "ocr": { "tessdata_dir": "D:/Books/tessdata" } }
```

With `tessdata_dir` set to `null`, the app reads the folder named by the `TESSDATA_PREFIX` environment variable
(a Tesseract installed outside the app) and never downloads into it.

## Languages

The default, `Latin+Devanagari`, was chosen on Vivekacūḍāmaṇi pages that mix English, IAST transliteration and
Devanagari verses. Compared with `eng+san`, it keeps IAST marks (`viśuddhasattvasya`, `svātmānubhūtiḥ`) and reads
Devanagari numerals (`॥११९॥`). Use `eng` alone for English-only books: it is faster.

## Speed and quality

- About 3 seconds per page per process; pages are shared across `workers` processes, so a 747-page book takes a
  few minutes on 16 cores.
- Each page file is written as soon as its page is read, so the output folder fills while the run goes, and the
  console shows `OCR 120 of 747 pages (25s, about 130s left)` lines. Use `-q` to hide them.
- Each OCR page records Tesseract's mean confidence (`winner.score`, and `ocr.mean_confidence` in the manifest).
  Printed book pages typically score 0.85 to 0.95; low values point to pages worth checking.
- Known limits: italic IAST can lose a mark (`gundh` for `guṇāḥ`), and decorative ornaments may read as a stray
  character. Page headers and numbers are part of the text.
- Lists with hanging labels: Tesseract's automatic layout can take the labels ((a), (b), ... or 1., 2., ...) for
  a column of their own, moving them, with the page number, away from their items, or dropping them. A page is
  read again as a single column when its text has two or more lines that are only a label, or when Tesseract's
  layout shows the signs: item blocks indented from the page's text edge, or a narrow block at that edge. That
  reading is used if more of its lines start with a label, or fewer labels stand alone. Pages with indented
  blocks are read twice, so a book with many such pages takes a little longer.
