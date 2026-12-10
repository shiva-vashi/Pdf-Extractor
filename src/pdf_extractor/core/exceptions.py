"""Errors the extractor raises on purpose. Anything else is a bug and is logged with its traceback."""

from __future__ import annotations

from typing import Any


class ExtractorError(Exception):
    """Base class for expected failures."""


class ConfigError(ExtractorError):
    """config.json or config.local.json is missing a key or has a bad value."""


class UsageError(ExtractorError):
    """The run was asked for something it can't do: no PDFs, a missing path, clashing book folders. `fields` go
    into the log event with the message."""

    def __init__(self, message: str, **fields: Any) -> None:
        super().__init__(message)
        self.fields = fields


class PdfError(ExtractorError):
    """A PDF can't be opened or read."""


class LlmError(ExtractorError):
    """The LLM provider failed: unreachable, a timeout, or an unusable reply."""
