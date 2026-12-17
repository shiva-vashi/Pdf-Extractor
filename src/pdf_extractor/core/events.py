"""Logging for the extractor: one run ID per invocation, a readable log and an ECS JSON event log.

Files written under the log directory, rotated at midnight and kept for LOG_KEEP_DAYS days:

    automation.log   one readable line per event
    events.jsonl     one Elastic Common Schema document per event, laid out to match the shared index template
                     (Metrics-Nest's elasticsearch/index-template.json; a copy is in tests/data)

The IDs on every event:

    app.run_id      one invocation
    trace.id        the book (its book ID), the same on every run, so one book can be followed across runs
    page            metadata slot 1 (app.metadataKey1Name "page") on events about one page

Other details go in the metadata slots app.metadataKey1Name/Value ... 10, in the order they were passed. The
template maps nothing else (it is `dynamic: false`), so a field it doesn't list can't be searched or charted.

Logging only goes to the files after configure_logging(); before that, the module logger has no handlers and records
are dropped by Python's last-resort handler (warnings and above).
"""

from __future__ import annotations

import json
import logging
import socket
import subprocess
import sys
import time
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from types import FrameType
from typing import Any

from pdf_extractor.core.exceptions import ConfigError, LlmError, PdfError, UsageError

LOGGER_NAME = "pdf_extractor"
SERVICE_NAME = "Pdf-Extractor"
ECS_VERSION = "8.11.0"
SCHEMA_VERSION = 1
READABLE_FILE = "automation.log"
JSON_FILE = "events.jsonl"
LOG_KEEP_DAYS = 90

METADATA_SLOTS = 10
MAX_SLOT_NAME = 64
MAX_SLOT_VALUE = 256
# Size caps, so one bad error can't bloat the index
MAX_MESSAGE = 2048
MAX_STACK_TRACE = 16384

HOSTNAME = socket.gethostname()

log = logging.getLogger(LOGGER_NAME)


class ErrorCode:
    """Stable groups for error.code. Messages differ every time; these don't, so failures can be counted by kind."""
    CONFIG = "config"
    USAGE = "usage"
    PDF = "pdf"
    LLM_UNREACHABLE = "llm_unreachable"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    NOT_FOUND = "not_found"
    PERMISSION = "permission_denied"
    IO = "io"
    DEPENDENCY = "dependency_missing"
    INTERRUPTED = "interrupted"
    UNKNOWN = "unknown"


# event.dataset by the first part of event.action. Anything not listed is "log".
_DATASETS = {
    "run": "run",
    "book": "item",
    "page": "method",
    "extract": "method",
    "ocr": "method",
    "combine": "method",
    "docx": "method",
    "html": "method",
    "llm": "llm",
}


def classify_error(exc: BaseException) -> tuple[str, bool]:
    """(error code, retryable) for an exception. An expected error wrapping another (`raise ... from exc`) is
    classified by its cause when the cause says more, so a download that failed to connect is `connection`."""
    if isinstance(exc, KeyboardInterrupt):
        return ErrorCode.INTERRUPTED, False
    if isinstance(exc, ImportError):
        return ErrorCode.DEPENDENCY, False
    if isinstance(exc, ConfigError):
        return ErrorCode.CONFIG, False
    if isinstance(exc, UsageError):
        return ErrorCode.USAGE, False
    cause = exc.__cause__
    if cause is not None and not isinstance(cause, (PdfError, LlmError)):
        code, retryable = classify_error(cause)
        if code != ErrorCode.UNKNOWN:
            return code, retryable
    text = f"{type(exc).__name__} {exc}".lower()
    if isinstance(exc, TimeoutError) or "timed out" in text or "timeout" in text:
        return ErrorCode.TIMEOUT, True
    if isinstance(exc, LlmError):
        return ErrorCode.LLM_UNREACHABLE, True
    if isinstance(exc, ConnectionError):
        return ErrorCode.CONNECTION, True
    if isinstance(exc, PdfError):
        return ErrorCode.PDF, False
    if isinstance(exc, FileNotFoundError):
        return ErrorCode.NOT_FOUND, False
    if isinstance(exc, PermissionError):
        # Usually a file open in another program, which may be closed before the next run.
        return ErrorCode.PERMISSION, True
    if isinstance(exc, OSError):
        return ErrorCode.IO, False
    return ErrorCode.UNKNOWN, False


def code_version() -> str:
    """The git commit being run, for service.version, so an event can be traced back to the code that wrote it."""
    try:
        out = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=Path(__file__).resolve().parent,
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


_TRUNCATED = "… [truncated]"


def truncate(text: str, limit: int) -> str:
    """`text`, cut to at most `limit` characters with a marker at the end when it was longer."""
    return text if len(text) <= limit else text[: limit - len(_TRUNCATED)] + _TRUNCATED


def slot_value(value: Any) -> str:
    """A metadata value as the string stored in a metadataKeyNValue slot. Numbers stay plain digits, so the index's
    numeric sub-field can sum and average them; lists are joined with ", "."""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, float):
        text = repr(round(value, 6))
    elif value is None:
        text = ""
    elif isinstance(value, (list, tuple)):
        text = ", ".join(slot_value(v) for v in value)
    else:
        text = str(value)
    return truncate(text, MAX_SLOT_VALUE)


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds).astimezone().isoformat(timespec="milliseconds")


def _compact(data: dict[str, Any]) -> dict[str, Any]:
    """`data` without None, "" or empty dicts, so a document only carries the fields that were set."""
    out: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            value = _compact(value)
        if value is None or value == "" or value == {}:
            continue
        out[key] = value
    return out


def ecs_document(record: logging.LogRecord, version: str = "", host: str = "") -> dict[str, Any]:
    """The record as an ECS document laid out like the shared index template. A record that isn't one of ours
    (no `event`) becomes a plain `log` event, or `error` when it carries an exception."""
    event: dict[str, Any] = getattr(record, "event", {})
    action = event.get("action") or f"{record.module}.{record.funcName}"
    exc = record.exc_info[1] if record.exc_info else None
    error: dict[str, Any] | None = event.get("error")
    if error is None and exc is not None:
        error = _error_info(exc, record.getMessage())
    if event:
        dataset = _DATASETS.get(action.split(".", 1)[0], "log")
    else:
        dataset = "error" if error else "log"
    outcome = event.get("outcome") or ("failure" if record.levelno >= logging.ERROR else "")
    duration_ms: float | None = event.get("duration_ms")
    end = record.created
    start = end - duration_ms / 1000 if duration_ms is not None else end

    slots: list[tuple[str, Any]] = []
    if event.get("page") is not None:
        slots.append(("page", event["page"]))
    slots.extend((event.get("metadata") or {}).items())
    app: dict[str, Any] = {"schema": SCHEMA_VERSION, "run_id": event.get("run_id", ""),
                           "retryable": error["retryable"] if error else None}
    for i, (name, value) in enumerate(slots[:METADATA_SLOTS], 1):
        app[f"metadataKey{i}Name"] = str(name)[:MAX_SLOT_NAME]
        app[f"metadataKey{i}Value"] = slot_value(value)
    if len(slots) > METADATA_SLOTS:
        app["metadataDropped"] = len(slots) - METADATA_SLOTS

    doc: dict[str, Any] = {
        "@timestamp": _iso(record.created),
        "message": truncate(record.getMessage(), MAX_MESSAGE),
        "log": {"level": record.levelname.lower(), "logger": event.get("logger") or record.name},
        "ecs": {"version": ECS_VERSION},
        "service": {"name": SERVICE_NAME, "version": version},
        "host": {"name": host or HOSTNAME},
        "event": {
            "kind": "event",
            "dataset": dataset,
            "action": action,
            "outcome": outcome,
            "start": _iso(start),
            "end": _iso(end),
            # ECS durations are nanoseconds; the shared Kibana data view shows them in milliseconds.
            "duration": int(duration_ms * 1_000_000) if duration_ms is not None else None,
        },
        "trace": {"id": event.get("book_id", "")},
        "app": app,
    }
    if error:
        doc["error"] = {"type": error["type"], "code": error["code"],
                        "message": truncate(error["message"], MAX_MESSAGE),
                        "stack_trace": truncate(error["stack_trace"], MAX_STACK_TRACE)}
    return _compact(doc)


def _error_info(exc: BaseException | None, message: str, with_stack: bool = True) -> dict[str, Any]:
    """error.type, .code, .message, .stack_trace and app.retryable for an exception, or for a failure that had none."""
    if exc is None:
        return {"type": "Error", "code": ErrorCode.UNKNOWN, "message": message, "stack_trace": "", "retryable": False}
    code, retryable = classify_error(exc)
    stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip() if with_stack else ""
    return {"type": type(exc).__name__, "code": code, "message": str(exc) or message, "stack_trace": stack,
            "retryable": retryable}


class _JsonFormatter(logging.Formatter):
    def __init__(self, version: str = "") -> None:
        super().__init__()
        self.version = version

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(ecs_document(record, self.version), ensure_ascii=False, default=str)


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


def _rotating(path: Path) -> TimedRotatingFileHandler:
    return TimedRotatingFileHandler(path, when="midnight", backupCount=LOG_KEEP_DAYS, encoding="utf-8")


def configure_logging(log_dir: Path, run_id: str, verbose: bool = False, quiet: bool = False,
                      extra_handler: logging.Handler | None = None) -> None:
    """Attach the console and both log files to the extractor's logger. Call once per run.

    `quiet` limits the console to warnings and errors. The files always get everything (DEBUG and up).
    `extra_handler` (ActionHub's progress events) is attached too, before the first event.
    """
    log.setLevel(logging.DEBUG)
    for handler in list(log.handlers):
        log.removeHandler(handler)
        handler.close()
    log_dir.mkdir(parents=True, exist_ok=True)
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.WARNING if quiet else (logging.DEBUG if verbose else logging.INFO))
    console.setFormatter(_ReadableFormatter())
    readable = _rotating(log_dir / READABLE_FILE)
    readable.setLevel(logging.DEBUG)
    readable.setFormatter(_ReadableFormatter())
    structured = _rotating(log_dir / JSON_FILE)
    structured.setLevel(logging.DEBUG)
    structured.setFormatter(_JsonFormatter(code_version()))
    handlers: list[logging.Handler] = [console, readable, structured]
    if extra_handler is not None:
        handlers.append(extra_handler)
    for handler in handlers:
        log.addHandler(handler)
    log.propagate = False
    LogContext(run_id).info("run.start", "run started", log_dir=str(log_dir))


def shutdown_logging() -> None:
    for handler in list(log.handlers):
        log.removeHandler(handler)
        handler.close()


def _caller_module() -> str:
    """The module that called into LogContext, skipping this module and contextlib, for log.logger."""
    frame: FrameType | None = sys._getframe(1)
    while frame is not None and frame.f_globals.get("__name__") in (__name__, "contextlib"):
        frame = frame.f_back
    return frame.f_globals.get("__name__", LOGGER_NAME) if frame is not None else LOGGER_NAME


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

    def _emit(self, level: int, action: str, message: str, outcome: str = "", duration_ms: float | None = None,
              exc_info: bool = False, error_info: dict[str, Any] | None = None, **metadata: Any) -> None:
        event = {"action": action, "outcome": outcome, "run_id": self.run_id, "book_id": self.book_id,
                 "page": self.page, "duration_ms": duration_ms, "metadata": metadata, "error": error_info,
                 "logger": _caller_module()}
        log.log(level, message, extra={"event": event}, exc_info=exc_info)

    def info(self, action: str, message: str, outcome: str = "", **metadata: Any) -> None:
        self._emit(logging.INFO, action, message, outcome, **metadata)

    def debug(self, action: str, message: str, outcome: str = "", **metadata: Any) -> None:
        self._emit(logging.DEBUG, action, message, outcome, **metadata)

    def warning(self, action: str, message: str, outcome: str = "", **metadata: Any) -> None:
        """A WARNING. With outcome "failure" (a failure that was handled, such as an LLM fallback) it carries
        error.type, .code and .message like error(), from the exception being handled if there is one."""
        error_info = None
        if outcome == "failure":
            error_info = _error_info(sys.exc_info()[1], message, with_stack=False)
        self._emit(logging.WARNING, action, message, outcome, error_info=error_info, **metadata)

    def error(self, action: str, message: str, exc_info: bool = False, **metadata: Any) -> None:
        """Log a failure at ERROR. Called while handling an exception, the event's error.type, .code and .message
        come from it; `exc_info` adds its stack trace (for errors that weren't expected)."""
        exc = sys.exc_info()[1]
        self._emit(logging.ERROR, action, message, "failure", exc_info=exc_info,
                   error_info=_error_info(exc, message, with_stack=exc_info), **metadata)

    @contextmanager
    def span(self, action: str, message: str, **metadata: Any) -> Iterator[dict[str, Any]]:
        """Times a step. Adds the duration and an outcome to the event. The yielded dict is the metadata, so the
        caller can add fields before the span ends. A failure is logged at ERROR, with its error.*, and re-raised."""
        started = time.perf_counter()
        fields: dict[str, Any] = dict(metadata)
        try:
            yield fields
        except Exception as exc:
            ms = (time.perf_counter() - started) * 1000
            self._emit(logging.ERROR, action, f"{message} failed", "failure", ms, exc_info=True,
                       error_info=_error_info(exc, message), **fields)
            raise
        ms = (time.perf_counter() - started) * 1000
        self._emit(logging.INFO, action, f"{message} done", "success", ms, **fields)
