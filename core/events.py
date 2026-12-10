"""Logging for the extractor: one run ID per invocation, a readable log and an ECS-style JSON event log.

Every event carries `run_id`, and the book and page when they apply. Files written under the log directory:

    automation.log   one readable line per event
    events.jsonl     one JSON document per event (Elastic Common Schema field names where ECS has one)

Both files are opened in append mode. Logging only goes to them after configure_logging(); before that, the
module logger has no handlers and records are dropped by Python's last-resort handler (warnings and above).
"""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOGGER_NAME = "pdf_extractor"
SERVICE_NAME = "Pdf-Extractor"
ECS_VERSION = "8.11.0"
READABLE_FILE = "automation.log"
JSON_FILE = "events.jsonl"

log = logging.getLogger(LOGGER_NAME)


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event: dict[str, Any] = getattr(record, "event", {})
        doc: dict[str, Any] = {
            "@timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "log.level": record.levelname.lower(),
            "message": record.getMessage(),
            "ecs.version": ECS_VERSION,
            "service.name": SERVICE_NAME,
            "event.action": event.get("action", "log"),
            "event.outcome": event.get("outcome", ""),
            "event.duration": event.get("duration_ms"),
            "app.run_id": event.get("run_id", ""),
            "app.book_id": event.get("book_id", ""),
            "app.page": event.get("page"),
            "app.metadata": event.get("metadata", {}),
        }
        if record.exc_info:
            doc["error.stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(doc, ensure_ascii=False, default=str)


class _ReadableFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event: dict[str, Any] = getattr(record, "event", {})
        ids = " ".join(f"{k}={event[k]}" for k in ("book_id", "page") if event.get(k) not in (None, ""))
        head = f"{self.formatTime(record, '%Y-%m-%d %H:%M:%S')} {record.levelname} [{event.get('run_id', '-')}]"
        text = f"{head} {ids + ' ' if ids else ''}{record.getMessage()}"
        if record.exc_info:
            text += "\n" + self.formatException(record.exc_info)
        return text


def new_run_id() -> str:
    return f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"


def configure_logging(log_dir: Path, run_id: str, verbose: bool = False, quiet: bool = False) -> None:
    """Attach the console and both log files to the extractor's logger. Call once per run.

    `quiet` limits the console to warnings and errors. The files always get everything (DEBUG and up).
    """
    log.setLevel(logging.DEBUG)
    for handler in list(log.handlers):
        log.removeHandler(handler)
        handler.close()
    log_dir.mkdir(parents=True, exist_ok=True)
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.WARNING if quiet else (logging.DEBUG if verbose else logging.INFO))
    console.setFormatter(_ReadableFormatter())
    readable = logging.FileHandler(log_dir / READABLE_FILE, encoding="utf-8")
    readable.setLevel(logging.DEBUG)
    readable.setFormatter(_ReadableFormatter())
    structured = logging.FileHandler(log_dir / JSON_FILE, encoding="utf-8")
    structured.setLevel(logging.DEBUG)
    structured.setFormatter(_JsonFormatter())
    for handler in (console, readable, structured):
        log.addHandler(handler)
    log.propagate = False
    log.info("run started", extra={"event": {"action": "run.start", "run_id": run_id,
                                             "metadata": {"log_dir": str(log_dir)}}})


def shutdown_logging() -> None:
    for handler in list(log.handlers):
        log.removeHandler(handler)
        handler.close()


class LogContext:
    """The IDs and event helpers every pipeline step receives. `child()` adds a book or page to the IDs."""

    def __init__(self, run_id: str, book_id: str = "", page: int | None = None) -> None:
        self.run_id = run_id
        self.book_id = book_id
        self.page = page

    def child(self, book_id: str | None = None, page: int | None = None) -> LogContext:
        return LogContext(self.run_id,
                          self.book_id if book_id is None else book_id,
                          self.page if page is None else page)

    def _emit(self, level: int, action: str, message: str, outcome: str = "",
              duration_ms: float | None = None, exc_info: bool = False, **metadata: Any) -> None:
        event = {"action": action, "outcome": outcome, "run_id": self.run_id, "book_id": self.book_id,
                 "page": self.page, "duration_ms": duration_ms, "metadata": metadata}
        log.log(level, message, extra={"event": event}, exc_info=exc_info)

    def info(self, action: str, message: str, outcome: str = "", **metadata: Any) -> None:
        self._emit(logging.INFO, action, message, outcome, **metadata)

    def debug(self, action: str, message: str, outcome: str = "", **metadata: Any) -> None:
        self._emit(logging.DEBUG, action, message, outcome, **metadata)

    def warning(self, action: str, message: str, outcome: str = "", **metadata: Any) -> None:
        self._emit(logging.WARNING, action, message, outcome, **metadata)

    def error(self, action: str, message: str, exc_info: bool = False, **metadata: Any) -> None:
        self._emit(logging.ERROR, action, message, "failure", exc_info=exc_info, **metadata)

    @contextmanager
    def span(self, action: str, message: str, **metadata: Any) -> Iterator[dict[str, Any]]:
        """Times a step. Adds `duration_ms` and an outcome to the event. The yielded dict is the metadata, so the
        caller can add fields before the span ends. A failure is logged at ERROR and re-raised."""
        started = time.perf_counter()
        fields: dict[str, Any] = dict(metadata)
        try:
            yield fields
        except Exception as exc:
            ms = (time.perf_counter() - started) * 1000
            fields["error"] = f"{type(exc).__name__}: {exc}"
            self._emit(logging.ERROR, action, f"{message} failed", "failure", ms, exc_info=True, **fields)
            raise
        ms = (time.perf_counter() - started) * 1000
        self._emit(logging.INFO, action, f"{message} done", "success", ms, **fields)
