"""The optional LLM step: builds the configured chooser and turns its answer into a winner, with fallbacks."""

from __future__ import annotations

import time

from pdf_extractor.config import LlmSettings
from pdf_extractor.core.events import LogContext
from pdf_extractor.core.exceptions import LlmError
from pdf_extractor.core.protocols import LlmChooser
from pdf_extractor.core.types import Candidate, LlmChoice
from pdf_extractor.llm.ollama import OllamaChooser


def build_chooser(settings: LlmSettings) -> LlmChooser | None:
    """None when the LLM is disabled (the default). Only the providers config.py allows are built."""
    if not settings.enabled:
        return None
    if settings.provider == "ollama":
        return OllamaChooser(settings.host, settings.model, settings.timeout_seconds)
    raise LlmError(f"unknown llm provider: {settings.provider}")


def choose_candidate(chooser: LlmChooser, candidates: list[Candidate], ctx: LogContext) -> LlmChoice:
    """Ask the chooser for an ID. Any failure, or an ID that isn't one of the candidates, becomes a fallback:
    `choice` is None and `fallback_reason` says why. The caller then keeps the top score's winner."""
    ids = {c.id for c in candidates}
    started = time.perf_counter()
    try:
        choice = chooser.choose(candidates)
    except LlmError as exc:
        ctx.warning("llm.fallback", "LLM failed; keeping the top score", "fallback", reason=str(exc),
                    provider=chooser.provider, model=chooser.model)
        return LlmChoice(chooser.provider, chooser.model, None, f"error: {exc}")
    except Exception as exc:
        # A bug in a provider must not stop the book. It is logged with its traceback and falls back the same way.
        ctx.error("llm.fallback", "LLM crashed; keeping the top score", exc_info=True,
                  provider=chooser.provider, model=chooser.model, error=f"{type(exc).__name__}: {exc}")
        return LlmChoice(chooser.provider, chooser.model, None, f"crash: {type(exc).__name__}")
    ms = (time.perf_counter() - started) * 1000
    ctx.info("llm.choose", "LLM choice", "success", duration_ms=ms, provider=chooser.provider,
             model=chooser.model, choice=choice, candidates=len(candidates))
    if choice not in ids:
        ctx.warning("llm.fallback", "LLM chose an unknown ID; keeping the top score", "fallback", choice=choice)
        return LlmChoice(chooser.provider, chooser.model, None, f"unknown id: {choice}")
    return LlmChoice(chooser.provider, chooser.model, choice)
