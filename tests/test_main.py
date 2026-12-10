import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pdf_extractor.config import settings as config
from pdf_extractor import main as cli
from pdf_extractor import tasks
from pdf_extractor.cli import arguments, console
from pdf_extractor.services import inputs
from pdf_extractor.services.exit_codes import ExitCode
from pdf_extractor.core.exceptions import LlmError, PdfError
from pdf_extractor.publishing.docx_book import DocxResult
from pdf_extractor.publishing.pdf_book import PdfResult
from support import FakeChooser, FakeExtractor, long_text

CLEAN = long_text()


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.books = self.root / "books"
        self.books.mkdir()
        (self.books / "one.pdf").write_bytes(b"%PDF-fake")
        (self.books / "two.pdf").write_bytes(b"%PDF-fake")
        (self.books / "notes.txt").write_text("not a pdf", encoding="utf-8")
        self.config = self.root / "config.json"
        self.config.write_text(json.dumps({
            "input_dir": None, "output_dir": "out", "log_dir": "logs", "min_text_chars": 20, "workers": 1,
            "extractors": {"enabled": ["pymupdf", "pdfplumber"]},
            "scoring": {"weights": {"script_validity": 0.4, "completeness": 0.3, "agreement": 0.3},
                        "conflict_threshold": 0.95},
            "ocr": {"enabled": False, "languages": "eng", "tessdata_dir": None, "dpi": 300, "iast_fixes": True},
            "combine": {"enabled": False},
            "docx": {"enabled": False},
            "html": {"enabled": False},
            "pdf": {"enabled": False, "fonts_dir": None},
            "llm": {"enabled": False, "provider": "ollama", "host": "http://localhost:11434",
                    "model": "m", "timeout_seconds": 5, "only_on_conflict": True},
        }), encoding="utf-8")

    def tearDown(self) -> None:
        for handler in list(logging.getLogger("pdf_extractor").handlers):
            logging.getLogger("pdf_extractor").removeHandler(handler)
            handler.close()
        self._tmp.cleanup()

    def fakes(self) -> list[FakeExtractor]:
        return [FakeExtractor("pymupdf", [CLEAN]), FakeExtractor("pdfplumber", [CLEAN])]

    def run_cli(self, *args: str, extractors: list | None = None) -> int:  # type: ignore[type-arg]
        argv = [*args, "--config", str(self.config), "--out", str(self.root / "out"),
                "--log-dir", str(self.root / "logs"), "-q"]
        # config.local.json is read from config.ROOT; point it at the temp folder so the developer's own file
        # (for example its input_dir) never leaks into a test.
        with mock.patch.object(config, "ROOT", self.root), \
                mock.patch.object(tasks, "build_extractors", return_value=extractors or self.fakes()),                 mock.patch.object(cli, "ConsoleReporter"):
            return cli.main(argv)

    def test_single_pdf_writes_pages_and_exits_zero(self) -> None:
        code = self.run_cli(str(self.books / "one.pdf"))
        self.assertEqual(code, ExitCode.OK)
        self.assertTrue((self.root / "out" / "one" / "pages" / "page-0001.json").exists())
        self.assertTrue((self.root / "out" / "one" / "manifest.json").exists())
        self.assertTrue((self.root / "logs" / "automation.log").exists())
        self.assertTrue((self.root / "logs" / "events.jsonl").exists())

    def test_folder_processes_only_pdfs_in_it(self) -> None:
        code = self.run_cli(str(self.books))
        self.assertEqual(code, ExitCode.OK)
        self.assertTrue((self.root / "out" / "one").is_dir())
        self.assertTrue((self.root / "out" / "two").is_dir())
        self.assertFalse((self.root / "out" / "notes").exists())

    def test_book_id_flag_renames_the_book_folder(self) -> None:
        code = self.run_cli(str(self.books / "one.pdf"), "--book-id", "gita")
        self.assertEqual(code, ExitCode.OK)
        self.assertTrue((self.root / "out" / "gita" / "pages" / "page-0001.json").exists())

    def test_book_id_with_several_pdfs_is_a_usage_error(self) -> None:
        self.assertEqual(self.run_cli(str(self.books), "--book-id", "x"), ExitCode.USAGE)

    def test_missing_path_is_a_usage_error(self) -> None:
        self.assertEqual(self.run_cli(str(self.root / "nope.pdf")), ExitCode.USAGE)

    def test_folder_without_pdfs_is_a_usage_error(self) -> None:
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(self.run_cli(str(empty)), ExitCode.USAGE)

    def test_bad_config_is_a_usage_error(self) -> None:
        self.config.write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_cli(str(self.books / "one.pdf")), ExitCode.USAGE)

    def test_unreadable_book_fails_the_run(self) -> None:
        broken = [FakeExtractor("pymupdf", error=PdfError("bad")),
                  FakeExtractor("pdfplumber", error=PdfError("bad"))]
        code = self.run_cli(str(self.books / "one.pdf"), extractors=broken)
        self.assertEqual(code, ExitCode.FAILED)

    def events(self) -> list[str]:
        lines = (self.root / "logs" / "events.jsonl").read_text("utf-8").splitlines()
        return [json.loads(line)["event.action"] for line in lines]

    def combined(self, book: str = "one") -> Path:
        return self.root / "out" / book / "combined.txt"

    def test_combined_text_is_off_by_default(self) -> None:
        self.assertEqual(self.run_cli(str(self.books / "one.pdf")), ExitCode.OK)
        self.assertFalse(self.combined().exists())

    def test_combine_flag_writes_the_combined_text_after_the_book(self) -> None:
        self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--combine"), ExitCode.OK)
        self.assertEqual(self.combined().read_text("utf-8"), f"--- page 1 ---\n{CLEAN.strip()}\n")

    def test_combine_from_config_and_no_combine_flag(self) -> None:
        data = json.loads(self.config.read_text("utf-8"))
        data["combine"]["enabled"] = True
        self.config.write_text(json.dumps(data), encoding="utf-8")
        self.run_cli(str(self.books / "one.pdf"), "--no-combine")
        self.assertFalse(self.combined().exists())
        self.run_cli(str(self.books / "one.pdf"))
        self.assertTrue(self.combined().exists())

    def test_combine_only_rebuilds_from_page_files_without_extracting(self) -> None:
        self.run_cli(str(self.books / "one.pdf"))
        page = self.root / "out" / "one" / "pages" / "page-0001.json"
        data = json.loads(page.read_text("utf-8"))
        data["winner"]["text"] = "edited by hand"
        page.write_text(json.dumps(data), encoding="utf-8")
        extractor = FakeExtractor("pymupdf", [CLEAN])
        self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--combine-only", extractors=[extractor]), ExitCode.OK)
        self.assertEqual(extractor.calls, 0)
        self.assertEqual(self.combined().read_text("utf-8"), "--- page 1 ---\nedited by hand\n")

    def test_combine_only_uses_the_book_id_flag(self) -> None:
        self.run_cli(str(self.books / "one.pdf"), "--book-id", "gita")
        self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--combine-only", "--book-id", "gita"), ExitCode.OK)
        self.assertTrue(self.combined("gita").exists())

    def test_combine_only_without_extracted_pages_fails(self) -> None:
        self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--combine-only"), ExitCode.FAILED)
        self.assertIn("combine.fail", self.events())

    def test_combine_reports_missing_pages(self) -> None:
        self.run_cli(str(self.books / "one.pdf"))
        manifest = self.root / "out" / "one" / "manifest.json"
        manifest.write_text(json.dumps({"pages": 3}), encoding="utf-8")
        self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--combine-only"), ExitCode.OK)
        self.assertIn("combine.gaps", self.events())
        self.assertIn("--- page 3 (missing) ---", self.combined().read_text("utf-8"))

    def fake_docx(self, folder: Path, book_id: str, sizes: dict) -> DocxResult:  # type: ignore[type-arg]
        path = folder / f"{book_id}.docx"
        path.write_bytes(b"docx")
        self.docx_calls.append((book_id, (folder / "combined.txt").read_text("utf-8")))
        return DocxResult(path=path, pages=1, text_pages=1, font_size=10.0, shrunk_pages=[1])

    def run_docx(self, *args: str, extractors: list | None = None) -> int:  # type: ignore[type-arg]
        self.docx_calls: list[tuple[str, str]] = []
        with mock.patch.object(tasks, "write_docx", side_effect=self.fake_docx), \
                mock.patch.object(tasks, "pdf_page_sizes", return_value={}):
            return self.run_cli(*args, extractors=extractors)

    def test_word_file_is_off_by_default(self) -> None:
        self.assertEqual(self.run_docx(str(self.books / "one.pdf")), ExitCode.OK)
        self.assertEqual(self.docx_calls, [])

    def test_docx_flag_writes_the_combined_text_then_the_word_file(self) -> None:
        self.assertEqual(self.run_docx(str(self.books / "one.pdf"), "--docx"), ExitCode.OK)
        self.assertEqual(self.docx_calls, [("one", f"--- page 1 ---\n{CLEAN.strip()}\n")])
        self.assertIn("docx.done", self.events())

    def test_docx_from_config_and_no_docx_flag(self) -> None:
        data = json.loads(self.config.read_text("utf-8"))
        data["docx"] = {"enabled": True}
        self.config.write_text(json.dumps(data), encoding="utf-8")
        self.run_docx(str(self.books / "one.pdf"), "--no-docx")
        self.assertEqual(self.docx_calls, [])
        self.run_docx(str(self.books / "one.pdf"))
        self.assertEqual(len(self.docx_calls), 1)

    def test_docx_only_keeps_an_edited_combined_text(self) -> None:
        self.run_cli(str(self.books / "one.pdf"), "--book-id", "gita", "--combine")
        self.combined("gita").write_text("--- page 1 ---\nedited\n", encoding="utf-8")
        extractor = FakeExtractor("pymupdf", [CLEAN])
        code = self.run_docx(str(self.books / "one.pdf"), "--docx-only", "--book-id", "gita", extractors=[extractor])
        self.assertEqual(code, ExitCode.OK)
        self.assertEqual((extractor.calls, self.docx_calls), (0, [("gita", "--- page 1 ---\nedited\n")]))

    def test_docx_only_makes_the_combined_text_when_missing(self) -> None:
        self.run_cli(str(self.books / "one.pdf"))
        self.assertEqual(self.run_docx(str(self.books / "one.pdf"), "--docx-only"), ExitCode.OK)
        self.assertTrue(self.combined().exists())
        self.assertEqual(len(self.docx_calls), 1)

    def test_no_word_file_when_the_combined_text_fails(self) -> None:
        self.assertEqual(self.run_docx(str(self.books / "one.pdf"), "--docx-only"), ExitCode.FAILED)
        self.assertEqual(self.docx_calls, [])

    def test_combine_only_and_docx_only_together(self) -> None:
        self.run_cli(str(self.books / "one.pdf"))
        self.assertEqual(self.run_docx(str(self.books / "one.pdf"), "--combine-only", "--docx-only"), ExitCode.OK)
        self.assertTrue(self.combined().exists())
        self.assertEqual(len(self.docx_calls), 1)

    def test_word_file_failure_fails_the_run(self) -> None:
        with mock.patch.object(tasks, "write_docx", side_effect=PdfError("couldn't write the Word file")), \
                mock.patch.object(tasks, "pdf_page_sizes", return_value={}):
            self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--docx"), ExitCode.FAILED)
        self.assertIn("docx.fail", self.events())

    def fake_pdf(self, folder: Path, book_id: str, sizes: dict, fonts_dir: Path | None) -> PdfResult:  # type: ignore[type-arg]
        path = folder / f"{book_id}.pdf"
        path.write_bytes(b"%PDF")
        self.pdf_calls.append((book_id, (folder / "combined.txt").read_text("utf-8"), fonts_dir))
        return PdfResult(path=path, pages=1, font_size=10.0, shrunk_pages=[1], links=2, bookmarks=3)

    def run_pdf(self, *args: str, extractors: list | None = None) -> int:  # type: ignore[type-arg]
        self.pdf_calls: list[tuple[str, str, Path | None]] = []
        self.docx_calls = []
        with mock.patch.object(tasks, "write_pdf", side_effect=self.fake_pdf), \
                mock.patch.object(tasks, "write_docx", side_effect=self.fake_docx), \
                mock.patch.object(tasks, "pdf_page_sizes", return_value={}):
            return self.run_cli(*args, extractors=extractors)

    def test_pdf_is_off_by_default(self) -> None:
        self.assertEqual(self.run_pdf(str(self.books / "one.pdf")), ExitCode.OK)
        self.assertEqual(self.pdf_calls, [])

    def test_pdf_flag_writes_the_combined_text_then_the_pdf_without_the_word_file(self) -> None:
        self.assertEqual(self.run_pdf(str(self.books / "one.pdf"), "--pdf"), ExitCode.OK)
        self.assertEqual(self.pdf_calls, [("one", f"--- page 1 ---\n{CLEAN.strip()}\n", None)])
        self.assertEqual(self.docx_calls, [])
        self.assertIn("pdf.done", self.events())

    def test_pdf_and_word_file_together_and_the_configured_fonts_folder(self) -> None:
        data = json.loads(self.config.read_text("utf-8"))
        data["pdf"] = {"enabled": True, "fonts_dir": "fonts"}
        self.config.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.run_pdf(str(self.books / "one.pdf"), "--docx"), ExitCode.OK)
        self.assertEqual((len(self.docx_calls), len(self.pdf_calls)), (1, 1))
        self.assertEqual(self.pdf_calls[0][2], self.root / "fonts")
        self.run_pdf(str(self.books / "one.pdf"), "--no-pdf")
        self.assertEqual(self.pdf_calls, [])

    def test_pdf_only_keeps_an_edited_combined_text(self) -> None:
        self.run_cli(str(self.books / "one.pdf"), "--book-id", "gita", "--combine")
        self.combined("gita").write_text("--- page 1 ---\nedited\n", encoding="utf-8")
        extractor = FakeExtractor("pymupdf", [CLEAN])
        code = self.run_pdf(str(self.books / "one.pdf"), "--pdf-only", "--book-id", "gita", extractors=[extractor])
        self.assertEqual(code, ExitCode.OK)
        self.assertEqual((extractor.calls, self.pdf_calls), (0, [("gita", "--- page 1 ---\nedited\n", None)]))

    def test_docx_only_and_pdf_only_together(self) -> None:
        self.run_cli(str(self.books / "one.pdf"))
        self.assertEqual(self.run_pdf(str(self.books / "one.pdf"), "--docx-only", "--pdf-only"), ExitCode.OK)
        self.assertEqual((len(self.docx_calls), len(self.pdf_calls)), (1, 1))

    def test_no_pdf_when_the_combined_text_fails(self) -> None:
        self.assertEqual(self.run_pdf(str(self.books / "one.pdf"), "--pdf-only"), ExitCode.FAILED)
        self.assertEqual(self.pdf_calls, [])

    def test_pdf_failure_fails_the_run_but_the_word_file_is_still_written(self) -> None:
        self.docx_calls = []
        with mock.patch.object(tasks, "write_pdf", side_effect=PdfError("font file(s) pala.ttf not found")), \
                mock.patch.object(tasks, "write_docx", side_effect=self.fake_docx), \
                mock.patch.object(tasks, "pdf_page_sizes", return_value={}):
            self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--docx", "--pdf"), ExitCode.FAILED)
        self.assertEqual(len(self.docx_calls), 1)
        self.assertIn("pdf.fail", self.events())

    def html_file(self, book: str = "one") -> Path:
        return self.root / "out" / book / f"{book}.html"

    def test_html_flag_writes_the_combined_text_then_a_printable_html_file(self) -> None:
        with mock.patch.object(tasks, "pdf_page_sizes", return_value={}):
            self.assertEqual(self.run_cli(str(self.books / "one.pdf"), "--html"), ExitCode.OK)
        self.assertTrue(self.combined().exists())
        self.assertIn(CLEAN.split(".")[0], self.html_file().read_text("utf-8"))
        self.assertIn("html.done", self.events())

    def test_html_only_keeps_an_edited_combined_text(self) -> None:
        self.run_cli(str(self.books / "one.pdf"), "--combine")
        self.combined().write_text("--- page 1 ---\nedited by hand\n", encoding="utf-8")
        extractor = FakeExtractor("pymupdf", [CLEAN])
        with mock.patch.object(tasks, "pdf_page_sizes", return_value={}):
            code = self.run_cli(str(self.books / "one.pdf"), "--html-only", extractors=[extractor])
        self.assertEqual((code, extractor.calls), (ExitCode.OK, 0))
        self.assertIn("edited by hand", self.html_file().read_text("utf-8"))

    def test_combine_flags_are_mutually_exclusive(self) -> None:
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            arguments.build_parser().parse_args(["--combine", "--combine-only"])

    def test_llm_flag_enables_the_chooser(self) -> None:
        with mock.patch.object(tasks, "build_chooser", return_value=None) as builder:
            self.run_cli(str(self.books / "one.pdf"), "--llm")
        self.assertTrue(builder.call_args.args[0].enabled)

    def test_no_llm_flag_disables_it_even_when_config_enables_it(self) -> None:
        data = json.loads(self.config.read_text("utf-8"))
        data["llm"]["enabled"] = True
        self.config.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(tasks, "build_chooser", return_value=None) as builder:
            self.run_cli(str(self.books / "one.pdf"), "--no-llm")
        self.assertFalse(builder.call_args.args[0].enabled)

    def test_llm_flags_are_mutually_exclusive(self) -> None:
        with self.assertRaises(SystemExit):
            cli.main([str(self.books), "--llm", "--no-llm"])

    def test_chooser_is_used_when_enabled(self) -> None:
        chooser = FakeChooser(answer="pdfplumber")
        extractors = [FakeExtractor("pymupdf", [CLEAN]), FakeExtractor("pdfplumber", [long_text("Other. ")])]
        with mock.patch.object(tasks, "build_chooser", return_value=chooser):
            code = self.run_cli(str(self.books / "one.pdf"), "--llm", extractors=extractors)
        self.assertEqual(code, ExitCode.OK)
        self.assertEqual(len(chooser.asked_with), 1)
        page = json.loads((self.root / "out" / "one" / "pages" / "page-0001.json").read_text("utf-8"))
        self.assertEqual(page["method"], "llm")

    def test_llm_failure_still_completes_the_run(self) -> None:
        chooser = FakeChooser(error=LlmError("down"))
        extractors = [FakeExtractor("pymupdf", [CLEAN]), FakeExtractor("pdfplumber", [long_text("Other. ")])]
        with mock.patch.object(tasks, "build_chooser", return_value=chooser):
            code = self.run_cli(str(self.books / "one.pdf"), "--llm", extractors=extractors)
        self.assertEqual(code, ExitCode.OK)

    def test_no_path_and_no_input_dir_is_a_usage_error(self) -> None:
        self.assertEqual(self.run_cli(), ExitCode.USAGE)

    def test_no_path_uses_input_dir_from_config_local(self) -> None:
        (self.root / "config.local.json").write_text(json.dumps({"input_dir": str(self.books)}), encoding="utf-8")
        self.assertEqual(self.run_cli(), ExitCode.OK)
        self.assertTrue((self.root / "out" / "one" / "pages" / "page-0001.json").exists())
        self.assertTrue((self.root / "out" / "two" / "pages" / "page-0001.json").exists())

    def test_named_path_wins_over_input_dir(self) -> None:
        (self.root / "config.local.json").write_text(json.dumps({"input_dir": str(self.books)}), encoding="utf-8")
        self.assertEqual(self.run_cli(str(self.books / "one.pdf")), ExitCode.OK)
        self.assertTrue((self.root / "out" / "one").exists())
        self.assertFalse((self.root / "out" / "two").exists())

    def test_missing_input_dir_is_a_usage_error(self) -> None:
        (self.root / "config.local.json").write_text(json.dumps({"input_dir": str(self.root / "nope")}),
                                                     encoding="utf-8")
        self.assertEqual(self.run_cli(), ExitCode.USAGE)

    def test_upper_case_pdf_extension_is_collected_on_every_os(self) -> None:
        (self.books / "THREE.PDF").write_bytes(b"%PDF-fake")
        self.assertEqual([p.name for p in inputs.collect_pdfs([str(self.books)])], ["one.pdf", "THREE.PDF", "two.pdf"])

    def test_pdfs_that_share_a_book_id_are_a_usage_error(self) -> None:
        other = self.root / "other"
        other.mkdir()
        (other / "My Book.pdf").write_bytes(b"%PDF-fake")
        (other / "My_Book.pdf").write_bytes(b"%PDF-fake")
        clashes = inputs.duplicate_book_ids(inputs.collect_pdfs([str(other)]))
        self.assertEqual(list(clashes), ["My_Book"])
        self.assertEqual(self.run_cli(str(other)), ExitCode.USAGE)
        self.assertFalse((self.root / "out" / "My_Book").exists())

    def test_book_ids_clash_case_insensitively(self) -> None:
        self.assertEqual(list(inputs.duplicate_book_ids([Path("a/Gita.pdf"), Path("b/gita.pdf")])), ["Gita"])
        self.assertEqual(inputs.duplicate_book_ids([Path("a/one.pdf"), Path("a/two.pdf")]), {})

    def test_console_is_switched_to_utf8(self) -> None:
        out, err = mock.Mock(), mock.Mock()
        with mock.patch.object(console.sys, "stdout", out), mock.patch.object(console.sys, "stderr", err):
            console.use_utf8_console()
        out.reconfigure.assert_called_once_with(encoding="utf-8", errors="backslashreplace")
        err.reconfigure.assert_called_once_with(encoding="utf-8", errors="backslashreplace")

    def test_collect_pdfs_is_sorted_and_non_recursive(self) -> None:
        nested = self.books / "sub"
        nested.mkdir()
        (nested / "deep.pdf").write_bytes(b"x")
        names = [p.name for p in inputs.collect_pdfs([str(self.books)])]
        self.assertEqual(names, ["one.pdf", "two.pdf"])


if __name__ == "__main__":
    unittest.main()
