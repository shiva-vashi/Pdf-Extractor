"""Pdf Extractor keeps ActionHub's task contract: task-manifest.json and the progress events of a run.

The contract's own checks are the copies in contract/actionhub/ (updated only by the actionhub-sync skill), so these
tests run without ActionHub's folder. They need the dev group's jsonschema and rfc3339-validator.
"""

import importlib.util
import io
import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

from pdf_extractor import main as cli
from pdf_extractor import tasks
from pdf_extractor.cli.arguments import build_parser, to_request
from pdf_extractor.config import settings as config
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.services import actionhub
from pdf_extractor.services.exit_codes import ExitCode
from support import FakeExtractor, long_text

REPO = Path(__file__).resolve().parent.parent
REGENERATE = "uv run python main.py --write-task-manifest"
RUN_ID = "ah-20261217-0600-3f2a"


def load_validate() -> ModuleType:
    """contract/actionhub/validate.py, imported by its path."""
    spec = importlib.util.spec_from_file_location("actionhub_validate", REPO / "contract" / "actionhub" / "validate.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate = load_validate()


def sample_value(spec: dict[str, Any]) -> Any:
    """A value of the input's type that its schema accepts."""
    return True if spec["type"] == "boolean" else "Sample value"


def without_clashes(task: dict[str, Any]) -> dict[str, Any]:
    """Every input of `task` set once, except the no_* half of each on/off pair, which argparse refuses beside its
    other half (the task's x-rules say so)."""
    names = task["inputs"]["properties"]
    return {name: sample_value(spec) for name, spec in names.items()
            if not (name.startswith("no_") and name[3:] in names)}


class ManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads((REPO / "task-manifest.json").read_text(encoding="utf-8"))

    def test_the_committed_manifest_follows_the_contract(self) -> None:
        # Act
        problems = validate.manifest_problems(self.manifest)

        # Assert
        self.assertEqual(problems, [])

    def test_the_committed_manifest_is_what_the_registry_writes_now(self) -> None:
        self.assertEqual(self.manifest, actionhub.task_manifest(),
                         f"task-manifest.json is out of date: run `{REGENERATE}` and keep the result")

    def test_the_manifest_lists_every_task_once_in_order(self) -> None:
        self.assertEqual([t["name"] for t in self.manifest["tasks"]], [t.name for t in tasks.TASKS])

    def test_exit_codes_are_the_ones_main_returns(self) -> None:
        self.assertEqual(self.manifest["invoke"]["exit_codes"], {
            str(int(ExitCode.OK)): "succeeded", str(int(ExitCode.FAILED)): "failed",
            str(int(ExitCode.USAGE)): "invalid_input",
        })

    def test_the_app_name_is_the_repository_folder(self) -> None:
        self.assertEqual(self.manifest["app"]["name"], REPO.name)

    def test_write_task_manifest_writes_two_space_json_with_a_final_newline_and_no_events(self) -> None:
        # Arrange
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        target = Path(folder.name) / "task-manifest.json"
        events = Path(folder.name) / "events.jsonl"
        out = io.StringIO()

        # Act
        with mock.patch.dict(os.environ, {actionhub.EVENTS_FILE_VAR: str(events)}), \
                mock.patch("sys.stdout", out), mock.patch.object(actionhub, "MANIFEST_FILE", target):
            code = cli.main(["--write-task-manifest"])

        # Assert
        self.assertEqual(code, ExitCode.OK)
        self.assertEqual(target.read_bytes().decode("utf-8"),
                         json.dumps(actionhub.task_manifest(), indent=2, ensure_ascii=False) + "\n")
        self.assertIn(str(target), out.getvalue())
        self.assertFalse(events.exists())


class CommandLineTests(unittest.TestCase):
    """ActionHub builds each command line from the manifest; main.py's own parser must read it back."""

    def setUp(self) -> None:
        self.manifest = actionhub.task_manifest()
        self.command = self.manifest["invoke"]["command"]

    def parse(self, task_name: str, inputs: dict[str, Any]) -> Any:
        argv = validate.build_argv(self.manifest, task_name, inputs)
        self.assertEqual(argv[:len(self.command)], self.command)
        return build_parser().parse_args(argv[len(self.command):])

    def test_every_task_with_every_input_parses_selects_the_task_and_gets_each_value(self) -> None:
        for entry, task in zip(self.manifest["tasks"], tasks.TASKS, strict=True):
            inputs = without_clashes(entry)
            with self.subTest(task=task.name):
                # Act
                args = self.parse(task.name, inputs)

                # Assert
                self.assertEqual(to_request(args).task_name, task.name)
                for declared in task.inputs:
                    if declared.name not in inputs:
                        continue
                    expected = [inputs["path"]] if declared.flag is None else inputs[declared.name]
                    self.assertEqual(getattr(args, declared.dest), expected, declared.name)

    def test_every_no_switch_parses_on_its_own(self) -> None:
        for entry in self.manifest["tasks"]:
            for name in (n for n in entry["inputs"]["properties"] if n.startswith("no_")):
                with self.subTest(task=entry["name"], input=name):
                    self.assertIs(getattr(self.parse(entry["name"], {name: True}), name), True)

    def test_every_task_with_no_inputs_parses_and_selects_the_task(self) -> None:
        for entry in self.manifest["tasks"]:
            with self.subTest(task=entry["name"]):
                args = self.parse(entry["name"], {})
                self.assertEqual(to_request(args).task_name, entry["name"])
                self.assertEqual(args.paths, [])

    def test_every_declared_flag_is_on_the_parser_with_its_kind(self) -> None:
        # Arrange
        actions = {s: a for a in build_parser()._actions for s in a.option_strings}
        for task in tasks.TASKS:
            for declared in (i for i in task.inputs if i.flag):
                with self.subTest(task=task.name, input=declared.name):
                    action = actions[declared.flag]

                    # Assert
                    self.assertEqual(action.dest, declared.dest)
                    self.assertEqual(action.nargs, 0 if declared.kind == "switch" else None)


class FailsOn(FakeExtractor):
    """A fake extractor that can't read the PDF named `stem`."""

    def __init__(self, name: str, stem: str) -> None:
        super().__init__(name, [long_text()])
        self.stem = stem

    def extract_pages(self, pdf_path: Path) -> list[str]:
        if pdf_path.stem == self.stem:
            raise PdfError(f"{pdf_path.name} is damaged")
        return super().extract_pages(pdf_path)


class ProgressEventTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.books = self.root / "books"
        self.books.mkdir()
        for name in ("one.pdf", "two.pdf"):
            (self.books / name).write_bytes(b"%PDF-fake")
        self.events_file = self.root / "hub" / "events.jsonl"
        self.events_file.parent.mkdir()
        self.config = self.root / "config.json"
        self.config.write_text(json.dumps({
            "input_dir": None, "output_dir": "out", "log_dir": "logs", "min_text_chars": 20, "workers": 1,
            "progress_log_percent": 0,
            "extractors": {"enabled": ["pymupdf"]},
            "scoring": {"weights": {"script_validity": 0.4, "completeness": 0.3, "agreement": 0.3},
                        "conflict_threshold": 0.95},
            "ocr": {"enabled": False, "languages": "eng", "tessdata_dir": None, "dpi": 300, "iast_fixes": True},
            "combine": {"enabled": False}, "docx": {"enabled": False}, "html": {"enabled": False},
            "llm": {"enabled": False, "provider": "ollama", "host": "http://localhost:11434",
                    "model": "m", "timeout_seconds": 5, "only_on_conflict": True},
        }), encoding="utf-8")
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop(actionhub.EVENTS_FILE_VAR, None)
        os.environ.pop(actionhub.RUN_ID_VAR, None)
        self.addCleanup(self.close_logging)

    @staticmethod
    def close_logging() -> None:
        logger = logging.getLogger("pdf_extractor")
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()

    def run_cli(self, *args: str) -> int:
        argv = [*args, "--config", str(self.config), "--out", str(self.root / "out"),
                "--log-dir", str(self.root / "logs"), "-q"]
        with mock.patch.object(config, "ROOT", self.root), \
                mock.patch.object(tasks, "build_extractors", return_value=[FailsOn("pymupdf", "two")]), \
                mock.patch.object(cli, "ConsoleReporter"):
            return cli.main(argv)

    def lines(self) -> list[str]:
        return self.events_file.read_text(encoding="utf-8").splitlines()

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.lines()]

    def test_a_run_started_by_actionhub_writes_valid_events_from_started_to_finished(self) -> None:
        # Arrange
        os.environ[actionhub.EVENTS_FILE_VAR] = str(self.events_file)
        os.environ[actionhub.RUN_ID_VAR] = RUN_ID

        # Act
        code = self.run_cli(str(self.books))

        # Assert
        events = self.events()
        self.assertEqual(code, ExitCode.FAILED)
        self.assertEqual(validate.event_problems(self.lines()), [])
        self.assertEqual(events[0]["event"], "run.started")
        self.assertEqual((events[-1]["event"], events[-1]["outcome"]), ("run.finished", "failed"))
        self.assertEqual(events[-1]["progress"], {"done": 2, "total": 2})
        self.assertEqual({e["run_id"] for e in events}, {RUN_ID})
        self.assertEqual([e["item"]["name"] for e in events if e["event"] == "item.started"], ["one.pdf", "two.pdf"])
        finished = [e for e in events if e["event"] == "item.finished"]
        self.assertEqual([(e["item"]["id"], e["item"]["status"]) for e in finished],
                         [("one", "succeeded"), ("two", "failed")])
        self.assertNotIn("error", finished[0])
        self.assertEqual(finished[1]["error"], {"message": "no extractor could read two.pdf"})
        self.assertEqual([e["progress"] for e in events if e["event"] == "run.progress"],
                         [{"done": 1, "total": 2}, {"done": 2, "total": 2}])
        self.assertIn("error", [e["level"] for e in events if e["event"] == "log"])

    def test_actionhub_run_id_is_the_runs_own_id_in_the_logs(self) -> None:
        # Arrange
        os.environ[actionhub.RUN_ID_VAR] = RUN_ID

        # Act
        self.run_cli(str(self.books / "one.pdf"))

        # Assert
        lines = (self.root / "logs" / "events.jsonl").read_text("utf-8").splitlines()
        self.assertEqual({json.loads(line)["app"]["run_id"] for line in lines}, {RUN_ID})

    def test_without_actionhub_run_id_the_events_carry_the_runs_own_id(self) -> None:
        # Arrange
        os.environ[actionhub.EVENTS_FILE_VAR] = str(self.events_file)

        # Act
        code = self.run_cli(str(self.books / "one.pdf"))

        # Assert
        events = self.events()
        self.assertEqual(code, ExitCode.OK)
        self.assertEqual(events[-1]["outcome"], "succeeded")
        self.assertRegex(events[0]["run_id"], r"^\d{8}-\d{6}-[0-9a-f]{4}$")

    def test_a_rebuild_sends_item_started_before_each_finish(self) -> None:
        # Arrange
        self.run_cli(str(self.books / "one.pdf"))
        os.environ[actionhub.EVENTS_FILE_VAR] = str(self.events_file)

        # Act
        code = self.run_cli("--combine-only", str(self.books / "one.pdf"))

        # Assert
        self.assertEqual(code, ExitCode.OK)
        self.assertEqual(validate.event_problems(self.lines()), [])
        self.assertEqual([e["event"] for e in self.events()],
                         ["run.started", "item.started", "item.finished", "run.progress", "run.finished"])

    def test_a_usage_error_ends_with_invalid_input(self) -> None:
        # Arrange
        os.environ[actionhub.EVENTS_FILE_VAR] = str(self.events_file)

        # Act
        code = self.run_cli(str(self.root / "missing.pdf"))

        # Assert
        self.assertEqual(code, ExitCode.USAGE)
        self.assertEqual(validate.event_problems(self.lines()), [])
        self.assertEqual(self.events()[-1]["outcome"], "invalid_input")

    def test_a_crash_ends_with_run_finished_failed(self) -> None:
        # Arrange
        os.environ[actionhub.EVENTS_FILE_VAR] = str(self.events_file)

        # Act
        with mock.patch.object(cli, "run_task", side_effect=RuntimeError("boom")):
            code = self.run_cli(str(self.books / "one.pdf"))

        # Assert
        self.assertEqual(code, ExitCode.FAILED)
        self.assertEqual(validate.event_problems(self.lines()), [])
        self.assertEqual(self.events()[-1]["outcome"], "failed")

    def test_without_the_events_file_nothing_is_written(self) -> None:
        # Arrange
        os.environ[actionhub.RUN_ID_VAR] = RUN_ID

        # Act
        code = self.run_cli(str(self.books))

        # Assert
        self.assertEqual(code, ExitCode.FAILED)
        self.assertEqual(list(self.events_file.parent.iterdir()), [])
        self.assertIsNone(actionhub.from_environment("r"))

    def test_a_write_that_fails_doesnt_stop_the_run(self) -> None:
        # Arrange: the events file's folder doesn't exist
        os.environ[actionhub.EVENTS_FILE_VAR] = str(self.root / "missing" / "events.jsonl")

        # Act
        with mock.patch("sys.stderr", io.StringIO()):
            code = self.run_cli(str(self.books / "one.pdf"))

        # Assert
        self.assertEqual(code, ExitCode.OK)


if __name__ == "__main__":
    unittest.main()
