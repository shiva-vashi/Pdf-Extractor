"""Settings: config.json, with config.local.json on top, validated into frozen dataclasses."""

from pdf_extractor.config.settings import (CombineSettings, DocxSettings, LlmSettings, OcrSettings, PdfSettings,
                                           ScoringSettings, Settings)

__all__ = ["CombineSettings", "DocxSettings", "LlmSettings", "OcrSettings", "PdfSettings", "ScoringSettings",
           "Settings"]
