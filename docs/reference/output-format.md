# Output format

> [Docs](../INDEX.md) › Reference › Output format · Last updated: 2026-12-10

Written to `<output_dir>/<book_id>/`:

- `page-0001.json`, `page-0002.json`, … one per page, numbered from 1 and zero-padded to four digits.
- `manifest.json`: one per book, summarizing the run.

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
| `has_text_layer` | `false` when the page has no usable text. `winner` is then `null`. |
| `method` | `score` (the top score won), `llm` (the LLM's choice won), or `no_text_layer`. |
| `conflict` | `true` when the extractors disagree beyond the threshold. |
| `llm` | `null` when the LLM wasn't asked. Otherwise `provider`, `model`, `choice` (the ID, or `null`) and `fallback_reason` (empty when the choice was used). |
| `flags` | Any of `no_text_layer`, `ocr_deferred`, `extractors_disagree`. |

Each candidate has `same_as_winner`. When it is `true` the candidate's `text` is `null`: its text is exactly the winner's, so it is stored once, in `winner.text`. A candidate that differs keeps its own normalized text, so a reviewer can compare what each library produced. On pages without a text layer every candidate keeps its (empty) text.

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
  "failed_pages": [],
  "failed_extractors": [],
  "extractors": ["pymupdf", "pdfplumber", "pypdf"],
  "scoring_weights": { "script_validity": 0.4, "completeness": 0.3, "agreement": 0.3 },
  "llm": { "enabled": false, "provider": null, "model": null, "choices": 0, "fallbacks": 0 }
}
```

A page whose file could not be written is listed in `failed_pages`, and the run exits with code 1.
