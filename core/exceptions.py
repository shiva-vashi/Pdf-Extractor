"""Errors the extractor raises on purpose. Anything else is a bug and is logged with its traceback."""

from __future__ import annotations


class ExtractorError(Exception):
    """Base class for expected failures."""


class ConfigError(ExtractorError):
    """config.json or config.local.json is missing a key or has a bad value."""


class PdfError(ExtractorError):
    """A PDF can't be opened or read."""


class LlmError(ExtractorError):
    """The LLM provider failed: unreachable, a timeout, or an unusable reply."""
