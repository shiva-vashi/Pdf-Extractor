import json
import tempfile
import unittest
from pathlib import Path

from pdf_extractor.core.types import Candidate, LlmChoice, PageResult
from pdf_extractor.storage.layout import book_dir, page_path, write_manifest, write_page
from pdf_extractor.utilities.files import read_json, safe_name, write_json, write_text


class FilesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_safe_name_replaces_windows_forbidden_characters(self) -> None:
        self.assertEqual(safe_name('a<b>:c"d/e'), "a_b__c_d_e")

    def test_safe_name_handles_reserved_names_and_empty(self) -> None:
        self.assertEqual(safe_name("CON"), "CON_")
        self.assertEqual(safe_name(" . "), "untitled")

    def test_write_text_writes_utf8_with_unix_line_ends_and_no_temp_file(self) -> None:
        target = Path(self._tmp.name) / "sub" / "combined.txt"
        write_text(target, "धर्म\nviśuddha\n")
        self.assertEqual(target.read_bytes(), "धर्म\nviśuddha\n".encode())
        self.assertEqual([p.name for p in target.parent.iterdir()], ["combined.txt"])

    def test_write_json_round_trips_unicode_and_leaves_no_temp_file(self) -> None:
        target = self.root / "sub" / "x.json"
        write_json(target, {"text": "धर्म"})
        self.assertEqual(read_json(target), {"text": "धर्म"})
        self.assertFalse((target.parent / "x.json.tmp").exists())

    def test_read_json_default_when_missing(self) -> None:
        self.assertIsNone(read_json(self.root / "missing.json"))
        self.assertEqual(read_json(self.root / "missing.json", default={}), {})


class OutputTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def result(self, page: int = 7) -> PageResult:
        winner = Candidate(id="pdfplumber", library="pdfplumber", text="some text", score=0.91,
                           components={"script_validity": 1.0})
        return PageResult("book", "book.pdf", page, (winner,), winner, "llm", True,
                          LlmChoice("ollama", "m", "pdfplumber"), ("extractors_disagree",))

    def test_page_file_name_is_zero_padded(self) -> None:
        self.assertEqual(page_path(self.root, "book", 7), self.root / "book" / "pages" / "page-0007.json")
        self.assertEqual(book_dir(self.root, "book"), self.root / "book")

    def test_write_page_writes_the_documented_fields(self) -> None:
        path = write_page(self.root, self.result())
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc["page"], 7)
        self.assertTrue(doc["has_text_layer"])
        self.assertEqual(doc["winner"]["id"], "pdfplumber")
        self.assertEqual(doc["winner"]["score"], 0.91)
        self.assertEqual(doc["method"], "llm")
        self.assertEqual(doc["llm"]["choice"], "pdfplumber")
        self.assertEqual(doc["flags"], ["extractors_disagree"])
        self.assertEqual(doc["candidates"][0]["components"], {"script_validity": 1.0})

    def test_candidate_text_equal_to_the_winner_is_not_repeated(self) -> None:
        winner = Candidate(id="pymupdf", library="pymupdf", text="same", score=0.9)
        twin = Candidate(id="pypdf", library="pypdf", text="same", score=0.9)
        other = Candidate(id="pdfplumber", library="pdfplumber", text="different", score=0.5)
        result = PageResult("book", "book.pdf", 1, (winner, twin, other), winner, "score", True)
        doc = json.loads(write_page(self.root, result).read_text(encoding="utf-8"))
        self.assertEqual(doc["winner"]["text"], "same")
        self.assertEqual([(c["text"], c["same_as_winner"]) for c in doc["candidates"]],
                         [(None, True), (None, True), ("different", False)])

    def test_page_without_winner_serializes_null(self) -> None:
        empty = PageResult("book", "book.pdf", 1, (), None, "no_text_layer", False, None,
                           ("no_text_layer", "ocr_deferred"))
        path = write_page(self.root, empty)
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsNone(doc["winner"])
        self.assertFalse(doc["has_text_layer"])
        self.assertIsNone(doc["llm"])

    def test_manifest_is_written_in_the_book_folder(self) -> None:
        path = write_manifest(self.root, "book", {"pages": 3})
        self.assertEqual(path, self.root / "book" / "manifest.json")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"pages": 3})


if __name__ == "__main__":
    unittest.main()
