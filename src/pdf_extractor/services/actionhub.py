"""ActionHub, the shared task portal (task contract v1, a copy in contract/actionhub/): the task manifest it reads,
and the progress events a run writes for it.

task_manifest() builds task-manifest.json from tasks.TASKS; `python main.py --write-task-manifest` rewrites it.

ActionHub starts main.py with two environment variables: ACTIONHUB_RUN_ID, which becomes the run's ID, and
ACTIONHUB_EVENTS_FILE, the file to append progress events to, one JSON object per line. When the events file isn't
set, nothing here runs: a run started by hand behaves as it always did. The events are mapped from the run's own
log events (core/events.py) by the log handler ActionHubEvents:

    run.start (the first)       -> run.started
    run.start (with `books`)    -> sets progress.total
    book.start                  -> item.started (the book ID and the PDF's file name)
    book.finish                 -> item.finished (and item.started first, for a book that sent no book.start),
                                   with the book's last error, then run.progress
    book.progress               -> log (info): how far a long book is
    any other WARNING or ERROR  -> log
    run.finish                  -> run.finished, its outcome from `exit_code` (OUTCOMES); nothing after it is sent

Events are best effort: a failed write is reported on stderr by logging and doesn't stop the run. The exit code
still decides how ActionHub sees the run (the manifest's invoke.exit_codes, also OUTCOMES).
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from pdf_extractor.services.exit_codes import ExitCode
from pdf_extractor.tasks import TASKS, TaskInput, TaskSpec

EVENTS_FILE_VAR = "ACTIONHUB_EVENTS_FILE"
RUN_ID_VAR = "ACTIONHUB_RUN_ID"
SCHEMA_VERSION = "1"
APP_NAME = "Pdf Extractor"
APP_DESCRIPTION = "Extracts the text layer of PDF books (OCR for pages without one), one JSON file per page."
COMMAND = ["uv", "run", "python", "main.py"]
MANIFEST_FILE = Path(__file__).resolve().parents[3] / "task-manifest.json"

# How ActionHub reads each exit code of main.py.
OUTCOMES: dict[int, str] = {ExitCode.OK: "succeeded", ExitCode.FAILED: "failed", ExitCode.USAGE: "invalid_input"}

MAX_MESSAGE = 2000


def task_manifest() -> dict[str, Any]:
    """task-manifest.json, as the contract's schema lays it out."""
    return {
        "schema_version": SCHEMA_VERSION,
        "app": {"name": APP_NAME, "description": APP_DESCRIPTION},
        "invoke": {"command": COMMAND, "exit_codes": {str(int(code)): outcome for code, outcome in OUTCOMES.items()}},
        "tasks": [_task(task) for task in TASKS],
    }


def _task(task: TaskSpec) -> dict[str, Any]:
    inputs: dict[str, Any] = {"type": "object", "properties": {i.name: _input(i) for i in task.inputs}}
    if task.rules:
        inputs["x-rules"] = list(task.rules)
    entry: dict[str, Any] = {"name": task.name, "description": task.description, "category": task.category,
                             "argv": list(task.argv), "inputs": inputs}
    if task.exclusive:
        entry["exclusive"] = True
    return entry


def _input(spec: TaskInput) -> dict[str, Any]:
    entry: dict[str, Any] = {"type": spec.type, "description": spec.description}
    if spec.default is not None:
        entry["default"] = spec.default
    if spec.flag:
        entry["x-cli"] = {"flag": spec.flag} if spec.kind == "value" else {"flag": spec.flag, "kind": spec.kind}
    return entry


def write_task_manifest(path: Path | None = None) -> Path:
    """Write the manifest to `path` (default: task-manifest.json at the repository root): 2-space indent, UTF-8, a
    final newline."""
    path = path or MANIFEST_FILE
    path.write_text(json.dumps(task_manifest(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return path


def environment_run_id() -> str:
    """The run ID ActionHub gave this run, or "" when ActionHub didn't start it."""
    return os.environ.get(RUN_ID_VAR, "").strip()


def from_environment(run_id: str) -> ActionHubEvents | None:
    """The handler that writes this run's progress events, or None when ACTIONHUB_EVENTS_FILE isn't set."""
    path = os.environ.get(EVENTS_FILE_VAR, "").strip()
    if not path:
        return None
    return ActionHubEvents(Path(path), run_id)


class ActionHubEvents(logging.Handler):
    """A log handler that appends the contract's progress events for the run's own events to `path`."""

    def __init__(self, path: Path, run_id: str) -> None:
        super().__init__(level=logging.DEBUG)
        self.path = path
        self.run_id = run_id
        self._run_started = False
        self._finished = False   # run.finished is the last event
        self._started: set[str] = set()   # the books that already have their item.started
        self._last_error: dict[str, str] = {}   # the latest error of the book being worked on
        self._current = ""
        self._done = 0
        self._total: int | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            lines = [json.dumps(e, ensure_ascii=False) + "\n" for e in self._events(record)]
            if lines:
                with self.path.open("a", encoding="utf-8") as f:
                    f.writelines(lines)
        except Exception:
            self.handleError(record)

    def _events(self, record: logging.LogRecord) -> Iterator[dict[str, Any]]:
        if self._finished:
            return
        event: dict[str, Any] = getattr(record, "event", {})
        action = event.get("action", "")
        metadata: dict[str, Any] = event.get("metadata") or {}
        if action == "run.start":
            if isinstance(metadata.get("books"), int):
                self._total = metadata["books"]
            if not self._run_started:
                self._run_started = True
                yield self._event("run.started")
        elif action == "run.finish":
            self._finished = True
            code = metadata.get("exit_code")
            outcome = OUTCOMES.get(code, "failed") if isinstance(code, int) else "failed"
            yield self._event("run.finished", outcome=outcome, progress=self._progress())
        elif action == "book.start":
            yield from self._item_started(event, metadata)
        elif action == "book.finish":
            yield from self._item_finished(event, metadata)
        elif action == "book.progress" or record.levelno >= logging.WARNING:
            level = "error" if record.levelno >= logging.ERROR else "warning" if record.levelno >= logging.WARNING \
                else "info"
            if level == "error":
                self._last_error[self._current] = record.getMessage()
            yield self._event("log", level=level, message=_message(record.getMessage()))

    def _item_started(self, event: dict[str, Any], metadata: dict[str, Any]) -> Iterator[dict[str, Any]]:
        item = _item(event, metadata)
        self._current = item["id"]
        if item["id"] not in self._started:
            self._started.add(item["id"])
            self._last_error.pop(item["id"], None)
            yield self._event("item.started", item=item)

    def _item_finished(self, event: dict[str, Any], metadata: dict[str, Any]) -> Iterator[dict[str, Any]]:
        item = _item(event, metadata)
        yield from self._item_started(event, metadata)
        self._done += 1
        progress = self._progress()
        ok = event.get("outcome") == "success"
        finished = self._event("item.finished", item={**item, "status": "succeeded" if ok else "failed"},
                               progress=progress)
        error = self._last_error.pop(item["id"], "") or self._last_error.pop("", "")
        if not ok and error:
            finished["error"] = {"message": _message(error)}
        self._current = ""
        yield finished
        yield self._event("run.progress", progress=progress)

    def _progress(self) -> dict[str, Any]:
        return {"done": self._done, "total": self._total}

    def _event(self, name: str, **fields: Any) -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "time": datetime.now().astimezone().isoformat(timespec="seconds"),
                "run_id": self.run_id, "event": name, **fields}


def _item(event: dict[str, Any], metadata: dict[str, Any]) -> dict[str, str]:
    """The contract's item for one book: its book ID, the same on every run, and its PDF's file name."""
    item_id = event.get("book_id") or "book"
    return {"id": item_id, "name": Path(str(metadata.get("source_pdf") or item_id)).name}


def _message(text: str) -> str:
    return (text.splitlines()[0] if text else "")[:MAX_MESSAGE]
