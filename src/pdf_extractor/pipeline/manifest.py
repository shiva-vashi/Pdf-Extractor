"""The book's manifest.json content, built from its summary and the settings it ran with."""

from __future__ import annotations

from datetime import datetime, timezone

from pdf_extractor.config import Settings
from pdf_extractor.pipeline.summary import BookSummary


def build_manifest(summary: BookSummary, settings: Settings, run_id: str) -> dict[str, object]:
    return {
        "book_id": summary.book_id,
        "source_pdf": summary.source_pdf,
        "run_id": run_id,
        "written_at": datetime.now(timezone.utc).isoformat(),
        "pages": summary.pages,
        "text_layer_pages": summary.text_layer_pages,
        "no_text_layer_pages": summary.no_text_layer_pages,
        "ocr_pages": summary.ocr_pages,
        "no_text_pages": summary.no_text_pages,
        "failed_pages": summary.failed_pages,
        "failed_extractors": summary.failed_extractors,
        "extractors": list(settings.extractors),
        "scoring_weights": settings.scoring.weights,
        "ocr": {
            "enabled": settings.ocr.enabled,
            "engine": "tesseract" if settings.ocr.enabled else None,
            "languages": settings.ocr.languages if settings.ocr.enabled else None,
            "dpi": settings.ocr.dpi if settings.ocr.enabled else None,
            "mean_confidence": (round(sum(summary.ocr_confidences) / len(summary.ocr_confidences), 4)
                                if summary.ocr_confidences else None),
        },
        "llm": {
            "enabled": settings.llm.enabled,
            "provider": settings.llm.provider if settings.llm.enabled else None,
            "model": settings.llm.model if settings.llm.enabled else None,
            "choices": summary.llm_choices,
            "fallbacks": summary.llm_fallbacks,
        },
    }
