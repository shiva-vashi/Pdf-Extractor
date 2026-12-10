from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Candidate:
    """One library's text for one page, with its score and the score's parts."""
    id: str                       # stable ID the LLM picks by, e.g. "pymupdf"
    library: str
    text: str                     # normalized text
    score: float = 0.0
    components: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "library": self.library,
            "text": self.text,
            "score": round(self.score, 4),
            "components": {k: round(v, 4) for k, v in self.components.items()},
        }


@dataclass(frozen=True)
class LlmChoice:
    """What the LLM was asked and answered. `choice` is None when the score decided the winner."""
    provider: str
    model: str
    choice: str | None
    fallback_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "choice": self.choice,
            "fallback_reason": self.fallback_reason,
        }


@dataclass(frozen=True)
class PageResult:
    """The decided output for one page. `winner` is None when the page has no text layer (OCR is deferred)."""
    book_id: str
    source_pdf: str
    page: int                     # 1-based
    candidates: tuple[Candidate, ...]
    winner: Candidate | None
    method: str                   # "score", "llm", or "no_text_layer"
    conflict: bool
    llm: LlmChoice | None = None
    flags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "book_id": self.book_id,
            "source_pdf": self.source_pdf,
            "page": self.page,
            "has_text_layer": self.winner is not None,
            "method": self.method,
            "conflict": self.conflict,
            "winner": None if self.winner is None else {
                "id": self.winner.id,
                "library": self.winner.library,
                "score": round(self.winner.score, 4),
                "text": self.winner.text,
            },
            "candidates": [c.to_dict() for c in self.candidates],
            "llm": None if self.llm is None else self.llm.to_dict(),
            "flags": list(self.flags),
        }
