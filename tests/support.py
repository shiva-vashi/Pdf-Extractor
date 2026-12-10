"""Fakes and builders shared by the tests. No test here needs a PDF library, an LLM server or the network."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pdf_extractor.config import Settings
from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import LlmError
from pdf_extractor.core.types import Candidate, OcrPage

WEIGHTS = {"script_validity": 0.40, "completeness": 0.30, "agreement": 0.30}


class FakeExtractor:
    """Returns the pages it was given, or raises the error it was given."""

    def __init__(self, name: str, pages: list[str] | None = None, error: Exception | None = None) -> None:
        self.name = name
        self._pages = pages or []
        self._error = error
        self.calls = 0

    def extract_pages(self, pdf_path: Path) -> list[str]:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return list(self._pages)


class FakeOcr:
    """Returns the given text per page (default for any page), or raises the error it was given."""

    name = "tesseract"
    languages = "eng"

    def __init__(self, pages: dict[int, OcrPage] | None = None, default: OcrPage | None = None,
                 error: Exception | None = None, fail_after: int = 0) -> None:
        self.fail_after = fail_after
        self.pages = pages or {}
        self.default = default
        self.error = error
        self.asked: list[list[int]] = []

    def ocr_pages(self, pdf_path: Path, pages: list[int]) -> Iterator[tuple[int, OcrPage]]:
        """Yields pages until `fail_after` pages (then raises `error`), like a real engine that stops part way."""
        self.asked.append(list(pages))
        for count, page in enumerate(pages):
            if self.error is not None and count >= self.fail_after:
                raise self.error
            read = self.pages.get(page, self.default)
            if read is not None:
                yield page, read
        if self.error is not None:
            raise self.error


class FakeChooser:
    """Answers with a fixed ID, or raises the error it was given. Records the candidate IDs it was asked about."""

    provider = "fake"
    model = "fake-model"

    def __init__(self, answer: str = "", error: Exception | None = None) -> None:
        self.answer = answer
        self.error = error
        self.asked_with: list[list[str]] = []

    def choose(self, candidates: list[Candidate]) -> str:
        self.asked_with.append([c.id for c in candidates])
        if self.error is not None:
            raise self.error
        return self.answer


def settings_for(root: Path, **overrides: Any) -> Settings:
    """Settings with output and logs under `root`. `overrides` replaces top-level keys of the config dict."""
    data: dict[str, Any] = {
        "input_dir": None,
        "output_dir": "out",
        "log_dir": "logs",
        "min_text_chars": 20,
        "workers": 1,
        "extractors": {"enabled": ["pymupdf", "pdfplumber"]},
        "scoring": {"weights": dict(WEIGHTS), "conflict_threshold": 0.95},
        "ocr": {"enabled": False, "languages": "eng", "tessdata_dir": None, "dpi": 300, "iast_fixes": True},
        "combine": {"enabled": False},
        "docx": {"enabled": False},
        "html": {"enabled": False},
        "pdf": {"enabled": False, "fonts_dir": None},
        "llm": {"enabled": False, "provider": "ollama", "host": "http://localhost:11434",
                "model": "test-model", "timeout_seconds": 5, "only_on_conflict": True},
    }
    data.update(overrides)
    return Settings.from_dict(data, root)


def context() -> LogContext:
    return LogContext(run_id="test-run")


def long_text(seed: str = "The soul is neither born, nor does it die. ") -> str:
    """Enough text to clear the default min_text_chars threshold."""
    return seed * 3


class RaisingLlm(LlmError):
    """An LlmError with a fixed message, for fallback tests."""
