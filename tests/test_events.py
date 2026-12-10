import json
import logging
import tempfile
import unittest
from pathlib import Path

from pdf_extractor.core.events import LogContext, configure_logging, new_run_id, shutdown_logging


class LoggingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.log_dir = Path(self._tmp.name) / "logs"
        self.run_id = new_run_id()

    def tearDown(self) -> None:
        shutdown_logging()
        self._tmp.cleanup()

    def events(self) -> list[dict]:  # type: ignore[type-arg]
        text = (self.log_dir / "events.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def test_run_id_has_timestamp_and_suffix(self) -> None:
        self.assertRegex(self.run_id, r"^\d{8}-\d{6}-[0-9a-f]{4}$")

    def test_both_log_files_are_written_with_the_run_id(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        ctx = LogContext(self.run_id, book_id="book", page=3)
        ctx.info("page.decided", "page decided", "success", winner="pymupdf")
        shutdown_logging()
        readable = (self.log_dir / "automation.log").read_text(encoding="utf-8")
        self.assertIn(self.run_id, readable)
        self.assertIn("book_id=book page=3", readable)
        docs = self.events()
        decided = [d for d in docs if d["event.action"] == "page.decided"][0]
        self.assertEqual(decided["app.run_id"], self.run_id)
        self.assertEqual(decided["app.book_id"], "book")
        self.assertEqual(decided["app.page"], 3)
        self.assertEqual(decided["app.metadata"], {"winner": "pymupdf"})
        self.assertEqual(decided["event.outcome"], "success")
        self.assertEqual(decided["ecs.version"], "8.11.0")

    def test_span_success_records_duration(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        with LogContext(self.run_id).span("extract.pages", "read") as fields:
            fields["pages"] = 4
        shutdown_logging()
        doc = [d for d in self.events() if d["event.action"] == "extract.pages"][0]
        self.assertEqual(doc["event.outcome"], "success")
        self.assertIsInstance(doc["event.duration"], float)
        self.assertEqual(doc["app.metadata"]["pages"], 4)

    def test_span_failure_is_logged_at_error_and_reraised(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        with self.assertRaises(ValueError):
            with LogContext(self.run_id).span("extract.pages", "read"):
                raise ValueError("boom")
        shutdown_logging()
        doc = [d for d in self.events() if d["event.action"] == "extract.pages"][0]
        self.assertEqual(doc["log.level"], "error")
        self.assertEqual(doc["event.outcome"], "failure")
        self.assertIn("ValueError: boom", doc["app.metadata"]["error"])
        self.assertIn("ValueError", doc["error.stack_trace"])

    def test_levels_and_child_contexts(self) -> None:
        configure_logging(self.log_dir, self.run_id, quiet=True)
        ctx = LogContext(self.run_id).child(book_id="b").child(page=2)
        ctx.warning("page.no_text_layer", "none", "fallback")
        ctx.error("page.fail", "bad", exc_info=False, error="x")
        ctx.debug("page.write", "written", "success")
        shutdown_logging()
        levels = {d["event.action"]: d["log.level"] for d in self.events()}
        self.assertEqual(levels["page.no_text_layer"], "warning")
        self.assertEqual(levels["page.fail"], "error")
        self.assertEqual(levels["page.write"], "debug")

    def test_configure_replaces_previous_handlers(self) -> None:
        configure_logging(self.log_dir, self.run_id)
        configure_logging(self.log_dir, self.run_id)
        self.assertEqual(len(logging.getLogger("pdf_extractor").handlers), 3)
        shutdown_logging()
        self.assertEqual(logging.getLogger("pdf_extractor").handlers, [])


if __name__ == "__main__":
    unittest.main()
