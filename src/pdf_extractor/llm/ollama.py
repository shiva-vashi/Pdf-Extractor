"""Ollama (local) as the LLM chooser. It calls Ollama's /api/chat over HTTP, so no client package is needed.

The model is told the candidate IDs and their texts, and must answer with one ID. It never writes text, and the
reply is accepted only when it names one of the candidates exactly (after trimming whitespace and quotes).
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from typing import Any

from pdf_extractor.core.exceptions import LlmError
from pdf_extractor.core.types import Candidate

PROVIDER = "ollama"
# Each candidate's text is cut to this many characters in the prompt, so a long page fits the model's context.
MAX_CHARS_PER_CANDIDATE = 6000

INSTRUCTIONS = (
    "Below are several text extractions of the same PDF page, each with an ID. Choose the one that is the most "
    "accurate reproduction of the page. Reply with the ID of that extraction and nothing else. Do not write, "
    "correct or translate any text."
)


def build_prompt(candidates: list[Candidate]) -> str:
    parts = [INSTRUCTIONS, ""]
    for cand in candidates:
        body = cand.text[:MAX_CHARS_PER_CANDIDATE]
        parts.append(f"=== ID: {cand.id} ===")
        parts.append(body)
        parts.append("")
    parts.append("Reply with one ID from: " + ", ".join(c.id for c in candidates))
    return "\n".join(parts)


def parse_choice(reply: str, ids: list[str]) -> str:
    """The candidate ID in `reply`. Raises LlmError when the reply names none of them, or more than one."""
    cleaned = reply.strip().strip("\"'`.* ").strip()
    if cleaned in ids:
        return cleaned
    found = [i for i in ids if i in reply]
    if len(found) == 1:
        return found[0]
    raise LlmError(f"the model's reply isn't one of the candidate IDs: {reply[:80]!r}")


class OllamaChooser:
    provider = PROVIDER

    def __init__(self, host: str, model: str, timeout_seconds: float) -> None:
        self.host = host.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def choose(self, candidates: list[Candidate]) -> str:
        ids = [c.id for c in candidates]
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": build_prompt(candidates)}],
            "stream": False,
            "options": {"temperature": 0},
        }
        reply = self._post("/api/chat", payload)
        return parse_choice(reply, ids)

    def _post(self, path: str, payload: dict[str, Any]) -> str:
        request = urllib.request.Request(
            self.host + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            raise LlmError(f"ollama at {self.host} didn't answer: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise LlmError("ollama returned something that isn't JSON") from exc
        message = body.get("message") if isinstance(body, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LlmError("ollama returned an empty reply")
        return content
