import json
import logging
import subprocess
import tempfile
import unittest
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any
from unittest import mock

from pdf_extractor.core.events import (LOG_KEEP_DAYS, ErrorCode, LogContext, classify_error, code_version,
                                       configure_logging, new_run_id, shutdown_logging, slot_value)
from pdf_extractor.core.exceptions import ConfigError, LlmError, PdfError, UsageError

TEMPLATE = Path(__file__).parent / "data" / "index-template.json"


def flatten(doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """{"event": {"action": "x"}} -> {"event.action": "x"}."""
    out: dict[str, Any] = {}
    for key, value in doc.items():
        if isinstance(value, dict):
            out.update(flatten(value, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = value
    return out


def mapped_fields(properties: dict[str, Any], prefix: str = "") -> set[str]:
    """Every leaf field the index template maps, as a dotted path."""
    fields: set[str] = set()
    for key, value in properties.items():
        if "properties" in value:
            fields |= mapped_fields(value["properties"], f"{prefix}{key}.")
        else:
            fields.add(f"{prefix}{key}")
    return fields


def slots(doc: dict[str, Any]) -> dict[str, str]:
    """The metadata slots of a flattened document as {name: value}."""
    return {doc[f"app.metadataKey{i}Name"]: doc[f"app.metadataKey{i}Value"]
            for i in range(1, 11) if f"app.metadataKey{i}Name" in doc}


class LoggingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.log_dir = Path(self._tmp.name) / "logs"
        self.run_id = new_run_id()

    def tearDown(self) -> None:
        shutdown_logging()
        self._tmp.cleanup()

    def events(self) -> list[dict[str, Any]]:
        text = (self.log_dir / "events.jsonl").read_text(encoding="utf-8")
        return [flatten(json.loads(line)) for line in text.splitlines() if line.strip()]

    def event(self, action: str) -> dict[str, Any]:
        return [d for d in self.events() if d["event.action"] == action][0]

    def test_run_id_has_timestamp_and_suffix(self) -> None:
        self.assertRegex(self.run_id, r"^\d{8}-\d{6}-[0-9a-f]{4}$")

    def test_page_event_carries_run_id_book_as_trace_and_page_in_slot_one(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        LogContext(self.run_id, book_id="book", page=3).info("page.decided", "page decided", "success",
                                                             winner="pymupdf")
        shutdown_logging()

        readable = (self.log_dir / "automation.log").read_text(encoding="utf-8")
        self.assertIn(self.run_id, readable)
        self.assertIn("book_id=book page=3", readable)
        doc = self.event("page.decided")
        self.assertEqual(doc["app.run_id"], self.run_id)
        self.assertEqual(doc["trace.id"], "book")
        self.assertEqual(doc["app.metadataKey1Name"], "page")
        self.assertEqual(doc["app.metadataKey1Value"], "3")
        self.assertEqual(doc["app.metadataKey2Name"], "winner")
        self.assertEqual(doc["app.metadataKey2Value"], "pymupdf")
        self.assertEqual(doc["event.outcome"], "success")
        self.assertEqual(doc["event.dataset"], "method")
        self.assertEqual(doc["event.kind"], "event")
        self.assertEqual(doc["ecs.version"], "8.11.0")
        self.assertEqual(doc["service.name"], "Pdf-Extractor")
        self.assertEqual(doc["app.schema"], 1)
        self.assertEqual(doc["log.logger"], __name__)

    def test_unset_fields_are_left_out(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        LogContext(self.run_id).info("run.note", "no outcome, book or page")
        shutdown_logging()

        doc = self.event("run.note")
        for absent in ("event.outcome", "event.duration", "trace.id", "error.type", "app.metadataKey1Name"):
            self.assertNotIn(absent, doc)

    def test_span_success_records_duration_in_nanoseconds_with_start_and_end(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        with LogContext(self.run_id).span("extract.pages", "read") as fields:
            fields["pages"] = 4
        shutdown_logging()

        doc = self.event("extract.pages")
        self.assertEqual(doc["event.outcome"], "success")
        self.assertIsInstance(doc["event.duration"], int)
        self.assertGreaterEqual(doc["event.duration"], 0)
        self.assertLessEqual(doc["event.start"], doc["event.end"])
        self.assertEqual(slots(doc), {"pages": "4"})

    def test_duration_ms_is_converted_to_nanoseconds(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        LogContext(self.run_id).info("ocr.pages", "OCR done", "success", duration_ms=1.5)
        shutdown_logging()

        self.assertEqual(self.event("ocr.pages")["event.duration"], 1_500_000)

    def test_span_failure_is_logged_at_error_with_error_fields_and_reraised(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        with self.assertRaises(ValueError):
            with LogContext(self.run_id).span("extract.pages", "read"):
                raise ValueError("boom")
        shutdown_logging()

        doc = self.event("extract.pages")
        self.assertEqual(doc["log.level"], "error")
        self.assertEqual(doc["event.outcome"], "failure")
        self.assertEqual(doc["error.type"], "ValueError")
        self.assertEqual(doc["error.message"], "boom")
        self.assertEqual(doc["error.code"], ErrorCode.UNKNOWN)
        self.assertIn("ValueError: boom", doc["error.stack_trace"])
        self.assertIs(doc["app.retryable"], False)

    def test_error_while_handling_an_exception_takes_its_type_and_code(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        try:
            raise PdfError("pymupdf can't read one.pdf")
        except PdfError:
            LogContext(self.run_id, book_id="one").error("extract.fail", "couldn't read", extractor="pymupdf")
        shutdown_logging()

        doc = self.event("extract.fail")
        self.assertEqual(doc["error.type"], "PdfError")
        self.assertEqual(doc["error.code"], ErrorCode.PDF)
        self.assertEqual(doc["error.message"], "pymupdf can't read one.pdf")
        self.assertNotIn("error.stack_trace", doc)
        self.assertEqual(slots(doc), {"extractor": "pymupdf"})

    def test_error_with_exc_info_adds_the_stack_trace(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        try:
            raise RuntimeError("bug")
        except RuntimeError:
            LogContext(self.run_id).error("run.crash", "the run crashed", exc_info=True)
        shutdown_logging()

        doc = self.event("run.crash")
        self.assertIn("RuntimeError: bug", doc["error.stack_trace"])
        self.assertIn("RuntimeError: bug", (self.log_dir / "automation.log").read_text(encoding="utf-8"))

    def test_error_outside_an_exception_has_a_generic_error(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        LogContext(self.run_id).error("run.usage", "no PDFs found")
        shutdown_logging()

        doc = self.event("run.usage")
        self.assertEqual(doc["error.type"], "Error")
        self.assertEqual(doc["error.code"], ErrorCode.UNKNOWN)
        self.assertEqual(doc["error.message"], "no PDFs found")

    def test_warning_with_failure_outcome_carries_error_fields_without_a_stack(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        try:
            raise LlmError("request timed out")
        except LlmError:
            LogContext(self.run_id).warning("llm.fallback", "LLM failed; keeping the top score", "failure")
        LogContext(self.run_id).warning("combine.gaps", "pages marked", "success")
        shutdown_logging()

        fallback = self.event("llm.fallback")
        self.assertEqual(fallback["log.level"], "warning")
        self.assertEqual(fallback["event.outcome"], "failure")
        self.assertEqual(fallback["error.code"], ErrorCode.TIMEOUT)
        self.assertNotIn("error.stack_trace", fallback)
        self.assertNotIn("error.type", self.event("combine.gaps"))

    def test_metadata_past_ten_slots_is_counted_as_dropped(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        LogContext(self.run_id, page=1).info("page.write", "many fields", **{f"k{i}": i for i in range(11)})
        shutdown_logging()

        doc = self.event("page.write")
        self.assertEqual(doc["app.metadataKey10Name"], "k8")
        self.assertNotIn("app.metadataKey11Name", doc)
        self.assertEqual(doc["app.metadataDropped"], 2)

    def test_plain_log_line_with_exception_becomes_an_error_event(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        try:
            raise FileNotFoundError("gone.pdf")
        except FileNotFoundError:
            logging.getLogger("pdf_extractor.somewhere").exception("plain line")
        shutdown_logging()

        doc = [d for d in self.events() if d["message"] == "plain line"][0]
        self.assertEqual(doc["event.dataset"], "error")
        self.assertEqual(doc["event.outcome"], "failure")
        self.assertEqual(doc["error.code"], ErrorCode.NOT_FOUND)
        self.assertEqual(doc["log.logger"], "pdf_extractor.somewhere")

    def test_levels_and_child_contexts(self) -> None:
        configure_logging(self.log_dir, self.run_id, quiet=True)
        ctx = LogContext(self.run_id).child(book_id="b").child(page=2)
        ctx.warning("page.no_text_layer", "none", "success")
        ctx.error("page.fail", "bad", exc_info=False)
        ctx.debug("page.write", "written", "success")
        shutdown_logging()

        levels = {d["event.action"]: d["log.level"] for d in self.events()}
        self.assertEqual(levels["page.no_text_layer"], "warning")
        self.assertEqual(levels["page.fail"], "error")
        self.assertEqual(levels["page.write"], "debug")
        self.assertEqual(self.event("page.fail")["trace.id"], "b")

    def test_every_field_written_is_mapped_by_the_index_template(self) -> None:
        template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
        mapped = mapped_fields(template["template"]["mappings"]["properties"])
        configure_logging(self.log_dir, self.run_id)
        ctx = LogContext(self.run_id, book_id="book", page=5)
        ctx.info("page.decided", "decided", "success", winner="pymupdf", scores=[0.9, 0.8], cached=True)
        ctx.warning("llm.fallback", "LLM chose an unknown ID", "failure", choice="x")
        ctx.info("book.done", "done", "success", duration_ms=12.5, **{f"k{i}": i for i in range(12)})
        with self.assertRaises(PdfError):
            with ctx.span("docx.done", "Word file"):
                raise PdfError("open in Word")
        try:
            raise LlmError("timed out")
        except LlmError:
            ctx.error("llm.fallback", "LLM failed", exc_info=True)
        logging.getLogger("pdf_extractor.x").warning("plain")
        shutdown_logging()

        unmapped = {field for doc in self.events() for field in doc} - mapped
        self.assertEqual(unmapped, set())

    def test_log_files_rotate_at_midnight_and_keep_ninety_days(self) -> None:
        configure_logging(self.log_dir, self.run_id)

        files = [h for h in logging.getLogger("pdf_extractor").handlers if isinstance(h, TimedRotatingFileHandler)]
        self.assertEqual(len(files), 2)
        for handler in files:
            self.assertEqual(handler.when, "MIDNIGHT")
            self.assertEqual(handler.backupCount, LOG_KEEP_DAYS)
        self.assertEqual(LOG_KEEP_DAYS, 90)

    def test_configure_replaces_previous_handlers(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        configure_logging(self.log_dir, self.run_id)
        self.assertEqual(len(logging.getLogger("pdf_extractor").handlers), 3)
        shutdown_logging()
        self.assertEqual(logging.getLogger("pdf_extractor").handlers, [])


class ClassifyErrorTests(unittest.TestCase):
    def test_errors_map_to_stable_codes(self) -> None:
        cases: list[tuple[BaseException, str, bool]] = [
            (KeyboardInterrupt(), ErrorCode.INTERRUPTED, False),
            (ImportError("tesserocr"), ErrorCode.DEPENDENCY, False),
            (ConfigError("bad key"), ErrorCode.CONFIG, False),
            (UsageError("no PDFs"), ErrorCode.USAGE, False),
            (LlmError("connection refused"), ErrorCode.LLM_UNREACHABLE, True),
            (LlmError("request timed out"), ErrorCode.TIMEOUT, True),
            (ConnectionResetError("reset"), ErrorCode.CONNECTION, True),
            (PdfError("no extractor could read x.pdf"), ErrorCode.PDF, False),
            (FileNotFoundError("x"), ErrorCode.NOT_FOUND, False),
            (PermissionError("locked"), ErrorCode.PERMISSION, True),
            (OSError("disk full"), ErrorCode.IO, False),
            (RuntimeError("bug"), ErrorCode.UNKNOWN, False),
        ]
        for exc, code, retryable in cases:
            with self.subTest(exc=repr(exc)):
                self.assertEqual(classify_error(exc), (code, retryable))

    def test_wrapped_error_is_classified_by_its_cause(self) -> None:
        try:
            try:
                raise TimeoutError("read timed out")
            except TimeoutError as inner:
                raise PdfError("couldn't download eng.traineddata") from inner
        except PdfError as exc:
            self.assertEqual(classify_error(exc), (ErrorCode.TIMEOUT, True))

    def test_wrapped_error_with_an_unknown_cause_keeps_its_own_code(self) -> None:
        try:
            try:
                raise RuntimeError("engine bug")
            except RuntimeError as inner:
                raise PdfError("OCR failed on x.pdf") from inner
        except PdfError as exc:
            self.assertEqual(classify_error(exc), (ErrorCode.PDF, False))


class SlotValueTests(unittest.TestCase):
    def test_values_become_strings_numbers_stay_plain(self) -> None:
        self.assertEqual(slot_value(True), "true")
        self.assertEqual(slot_value(None), "")
        self.assertEqual(slot_value(42), "42")
        self.assertEqual(slot_value(1 / 3), "0.333333")
        self.assertEqual(slot_value(["pymupdf", "pypdf"]), "pymupdf, pypdf")

    def test_long_values_are_truncated(self) -> None:
        self.assertTrue(slot_value("x" * 1000).endswith("[truncated]"))
        self.assertEqual(len(slot_value("x" * 1000)), 256)


class CodeVersionTests(unittest.TestCase):
    def test_unknown_when_git_is_missing(self) -> None:
        with mock.patch("pdf_extractor.core.events.subprocess.run", side_effect=OSError("no git")):
            self.assertEqual(code_version(), "unknown")

    def test_git_output_is_returned(self) -> None:
        done = subprocess.CompletedProcess([], 0, stdout="abc1234\n", stderr="")
        with mock.patch("pdf_extractor.core.events.subprocess.run", return_value=done):
            self.assertEqual(code_version(), "abc1234")


if __name__ == "__main__":
    unittest.main()
