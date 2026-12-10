# OCR for scanned books

> [Docs](../INDEX.md) › Guides › OCR · Last updated: 2026-12-10

A scanned book has no text layer: each page is a picture of text. Those pages are rendered as images and read by
Tesseract OCR. Pages that do have a text layer never go to OCR.

## What is installed, and where

| Piece | Where | Notes |
|---|---|---|
| Tesseract engine | `.venv`, inside the `tesserocr` package | Installed by `setup-env` with the other packages. Nothing in Program Files, no PATH change, no admin rights. Rebuilding or deleting `.venv` removes it. |
| Language files (`*.traineddata`) | `ocr.tessdata_dir`, for example `D:\Work\Meta data\Pdf-Extractor\tessdata` | Plain data files, not installed. Too large for git. |

## Get the language files

Download them from the official `tessdata_best` repository into your `tessdata_dir`:

```powershell
$t = "D:\Work\Meta data\Pdf-Extractor\tessdata"; New-Item -ItemType Directory -Force $t | Out-Null
Invoke-WebRequest https://github.com/tesseract-ocr/tessdata_best/raw/main/script/Latin.traineddata -OutFile "$t\Latin.traineddata"
Invoke-WebRequest https://github.com/tesseract-ocr/tessdata_best/raw/main/script/Devanagari.traineddata -OutFile "$t\Devanagari.traineddata"
```

Then point the app at the folder in `config.local.json`:

```json
{ "ocr": { "tessdata_dir": "D:/Work/Meta data/Pdf-Extractor/tessdata" } }
```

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
