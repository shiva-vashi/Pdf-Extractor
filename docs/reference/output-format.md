# Output format

> [Docs](../INDEX.md) › Reference › Output format · Last updated: 2026-12-10

Written to `<output_dir>/<book_id>/`:

- `pages/page-0001.json`, `pages/page-0002.json`, … one per page in the `pages` folder, numbered from 1 and
  zero-padded to four digits.
- `manifest.json`: one per book, summarizing the run.
- `combined.txt`: the whole book as one UTF-8 text file, only when `combine.enabled` or `--combine` is on (or
  rebuilt with `--combine-only`). See [Combined text](#combined-text).
- `<book_id>.docx`: `combined.txt` as an editable Word file, one Word page per book page, only when
  `docx.enabled` or `--docx` is on (or rebuilt with `--docx-only`). See [Word file](#word-file).

## Page file

```json
{
  "book_id": "gita",
  "source_pdf": "gita.pdf",
  "page": 42,
  "has_text_layer": true,
  "method": "score",
  "conflict": false,
  "winner": { "id": "pymupdf", "library": "pymupdf", "score": 0.9731, "text": "…" },
  "candidates": [
    {
      "id": "pymupdf",
      "library": "pymupdf",
      "text": null,
      "same_as_winner": true,
      "score": 0.9731,
      "components": { "script_validity": 1.0, "completeness": 1.0, "agreement": 0.9120 }
    }
  ],
  "llm": null,
  "flags": []
}
```

| Field | Meaning |
|---|---|
| `has_text_layer` | `false` when the page has no usable text layer. Its text, if any, then came from OCR (`method: ocr`); `winner` is `null` when OCR found none either. |
| `method` | `score` (the top score won), `llm` (the LLM's choice won), `ocr` (no text layer; the OCR text won), or `no_text_layer` (no text at all). |
| `conflict` | `true` when the extractors disagree beyond the threshold. |
| `llm` | `null` when the LLM wasn't asked. Otherwise `provider`, `model`, `choice` (the ID, or `null`) and `fallback_reason` (empty when the choice was used). |
| `flags` | Any of `no_text_layer`, `ocr` (read by OCR), `ocr_no_text` (OCR found too little: blank page), `ocr_deferred` (OCR off or failed), `extractors_disagree`. |

Each candidate has `same_as_winner`. When it is `true` the candidate's `text` is `null`: its text is exactly the winner's, so it is stored once, in `winner.text`. A candidate that differs keeps its own normalized text, so a reviewer can compare what each library produced. On pages without a text layer every candidate keeps its (empty) text.

## Combined text

Each page's `winner.text`, in page order, exactly as in the page file (nothing removed: running headers and
page numbers stay). A marker line before each page traces any passage back to its `pages/page-NNNN.json`:

```text
--- page 1 ---
VIVEKACŪDĀMANI

--- page 2 (no text) ---

--- page 3 ---
तृप्तिः प्रहर्षः परमात्मनिष्ठा …
```

| Marker | Meaning |
|---|---|
| `--- page N ---` | The page's text follows. |
| `--- page N (no text) ---` | The page has no winner: blank, or no text even by OCR. |
| `--- page N (missing) ---` | The manifest counts the page but its file wasn't written (see `failed_pages`). |
| `--- page N (unreadable) ---` | The page file exists but isn't valid JSON or has no text field. |

It is rebuilt from the page files every time, so edits made to page files show up after `--combine-only`.

## Word file

An editable Word copy of `combined.txt`, laid out page per page: each book page starts a new Word page at the
PDF's page size, so Word's page numbers match the PDF's. The `--- page N ---` marker lines are dropped, and each
page keeps its line breaks, so verses stay verses. Blank lines start new paragraphs.

- **Fonts:** scanned PDFs carry no fonts, so the text uses Palatino Linotype (close to most printed books, and it
  has the IAST marks) and Nirmala UI for Devanagari. Both ship with Windows.
- **Size:** one size for the whole book, the largest of 10, 9.5, 9, 8.5 or 8 pt at which all but 2% of the pages
  fit on one Word page. Those few pages are set smaller on their own (logged as `smaller_text_pages`), so no page
  runs onto the next and shifts the rest. Line spacing is fixed, a little wider for Devanagari.
- **Edits:** fix OCR mistakes in `combined.txt`, then run `--docx-only`: it keeps your edited `combined.txt` and
  rebuilds only the Word file. Edits made in Word itself are lost when the file is rebuilt.
- **Close it first:** Windows can't replace a `.docx` that is open in Word; the run says so and leaves the old file.

## Manifest

```json
{
  "book_id": "gita",
  "source_pdf": "gita.pdf",
  "run_id": "20261209-101500-a1b2",
  "written_at": "2026-12-09T10:15:02+00:00",
  "pages": 120,
  "text_layer_pages": 118,
  "no_text_layer_pages": [3, 77],
  "ocr_pages": 1,
  "no_text_pages": [77],
  "failed_pages": [],
  "failed_extractors": [],
  "extractors": ["pymupdf", "pdfplumber", "pypdf"],
  "scoring_weights": { "script_validity": 0.4, "completeness": 0.3, "agreement": 0.3 },
  "ocr": { "enabled": true, "engine": "tesseract", "languages": "Latin+Devanagari", "dpi": 300, "mean_confidence": 0.93 },
  "llm": { "enabled": false, "provider": null, "model": null, "choices": 0, "fallbacks": 0 }
}
```

An OCR page's winner (and its candidate, last in `candidates`) has `id` and `library` `tesseract`, and `score`
and `components.ocr_confidence` hold Tesseract's mean word confidence from 0 to 1.

`no_text_layer_pages` lists every page without a text layer; `ocr_pages` counts those OCR read; `no_text_pages`
lists the pages left without any text.

A page whose file could not be written is listed in `failed_pages`, and the run exits with code 1.
