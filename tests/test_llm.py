import json
import socket
import unittest
import urllib.error
from typing import Any
from unittest import mock

from pdf_extractor.config import LlmSettings
from pdf_extractor.core.exceptions import LlmError
from pdf_extractor.core.types import Candidate
from pdf_extractor.llm import build_chooser, choose_candidate
from pdf_extractor.llm.ollama import MAX_CHARS_PER_CANDIDATE, OllamaChooser, build_prompt, parse_choice
from support import FakeChooser, context

IDS = ["pymupdf", "pdfplumber"]


def candidates() -> list[Candidate]:
    return [Candidate(id="pymupdf", library="pymupdf", text="alpha"),
            Candidate(id="pdfplumber", library="pdfplumber", text="beta")]


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def ollama_reply(content: str) -> _Response:
    return _Response(json.dumps({"message": {"role": "assistant", "content": content}}).encode("utf-8"))


class ParseChoiceTests(unittest.TestCase):
    def test_exact_id(self) -> None:
        self.assertEqual(parse_choice("pdfplumber", IDS), "pdfplumber")

    def test_quotes_punctuation_and_whitespace_are_trimmed(self) -> None:
        self.assertEqual(parse_choice('  "pymupdf".\n', IDS), "pymupdf")
        self.assertEqual(parse_choice("`pdfplumber`", IDS), "pdfplumber")

    def test_id_inside_a_sentence_is_accepted_when_unambiguous(self) -> None:
        self.assertEqual(parse_choice("I choose pdfplumber.", IDS), "pdfplumber")

    def test_ambiguous_or_unknown_reply_is_rejected(self) -> None:
        with self.assertRaises(LlmError):
            parse_choice("pymupdf or pdfplumber", IDS)
        with self.assertRaises(LlmError):
            parse_choice("tesseract", IDS)


class PromptTests(unittest.TestCase):
    def test_prompt_lists_ids_and_forbids_rewriting(self) -> None:
        prompt = build_prompt(candidates())
        self.assertIn("=== ID: pymupdf ===", prompt)
        self.assertIn("Do not write, correct or translate", prompt)
        self.assertIn("Reply with one ID from: pymupdf, pdfplumber", prompt)

    def test_long_candidate_is_cut_for_the_prompt(self) -> None:
        long = [Candidate(id="a", library="a", text="x" * (MAX_CHARS_PER_CANDIDATE + 50))]
        self.assertNotIn("x" * (MAX_CHARS_PER_CANDIDATE + 1), build_prompt(long))


class OllamaChooserTests(unittest.TestCase):
    def chooser(self) -> OllamaChooser:
        return OllamaChooser("http://localhost:11434/", "qwen3:14b", 5)

    def test_posts_to_api_chat_and_parses_the_id(self) -> None:
        with mock.patch("urllib.request.urlopen", return_value=ollama_reply("pdfplumber")) as opened:
            choice = self.chooser().choose(candidates())
        self.assertEqual(choice, "pdfplumber")
        request = opened.call_args.args[0]
        self.assertEqual(request.full_url, "http://localhost:11434/api/chat")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "qwen3:14b")
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["options"], {"temperature": 0})
        self.assertEqual(opened.call_args.kwargs["timeout"], 5)

    def test_unreachable_server_is_an_llm_error(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("refused")):
            with self.assertRaisesRegex(LlmError, "didn't answer"):
                self.chooser().choose(candidates())

    def test_timeout_is_an_llm_error(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=socket.timeout("slow")):
            with self.assertRaises(LlmError):
                self.chooser().choose(candidates())

    def test_non_json_reply_is_an_llm_error(self) -> None:
        with mock.patch("urllib.request.urlopen", return_value=_Response(b"<html>")):
            with self.assertRaisesRegex(LlmError, "isn't JSON"):
                self.chooser().choose(candidates())

    def test_empty_content_is_an_llm_error(self) -> None:
        body = json.dumps({"message": {"content": "  "}}).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_Response(body)):
            with self.assertRaisesRegex(LlmError, "empty"):
                self.chooser().choose(candidates())

    def test_missing_message_is_an_llm_error(self) -> None:
        with mock.patch("urllib.request.urlopen", return_value=_Response(b"[]")):
            with self.assertRaises(LlmError):
                self.chooser().choose(candidates())


class BuildChooserTests(unittest.TestCase):
    def settings(self, enabled: bool) -> LlmSettings:
        return LlmSettings(enabled=enabled, provider="ollama", host="http://h", model="m",
                           timeout_seconds=1, only_on_conflict=True)

    def test_disabled_means_no_chooser(self) -> None:
        self.assertIsNone(build_chooser(self.settings(False)))

    def test_enabled_builds_ollama(self) -> None:
        chooser = build_chooser(self.settings(True))
        self.assertIsInstance(chooser, OllamaChooser)

    def test_unknown_provider_is_rejected(self) -> None:
        bad = LlmSettings(enabled=True, provider="nope", host="h", model="m", timeout_seconds=1,
                          only_on_conflict=True)
        with self.assertRaises(LlmError):
            build_chooser(bad)


class ChooseCandidateTests(unittest.TestCase):
    def test_valid_id_is_the_choice(self) -> None:
        choice = choose_candidate(FakeChooser(answer="pymupdf"), candidates(), context())
        self.assertEqual(choice.choice, "pymupdf")
        self.assertEqual(choice.fallback_reason, "")
        self.assertEqual(choice.provider, "fake")

    def test_unknown_id_is_a_fallback(self) -> None:
        choice = choose_candidate(FakeChooser(answer="nope"), candidates(), context())
        self.assertIsNone(choice.choice)
        self.assertIn("unknown id", choice.fallback_reason)

    def test_llm_error_is_a_fallback(self) -> None:
        choice = choose_candidate(FakeChooser(error=LlmError("down")), candidates(), context())
        self.assertIsNone(choice.choice)
        self.assertIn("down", choice.fallback_reason)

    def test_fallback_is_logged_as_a_handled_failure_with_its_error_code(self) -> None:
        with self.assertLogs("pdf_extractor", level="WARNING") as logs:
            choose_candidate(FakeChooser(error=LlmError("connection refused")), candidates(), context())

        record = logs.records[0]
        self.assertEqual(record.levelname, "WARNING")
        self.assertEqual(record.event["action"], "llm.fallback")
        self.assertEqual(record.event["outcome"], "failure")
        self.assertEqual(record.event["error"]["type"], "LlmError")
        self.assertEqual(record.event["error"]["code"], "llm_unreachable")

    def test_unknown_id_fallback_is_a_failure_without_an_exception(self) -> None:
        with self.assertLogs("pdf_extractor", level="WARNING") as logs:
            choose_candidate(FakeChooser(answer="nope"), candidates(), context())

        event = logs.records[0].event
        self.assertEqual(event["outcome"], "failure")
        self.assertEqual(event["error"]["type"], "Error")
        self.assertEqual(event["metadata"], {"choice": "nope"})

    def test_crash_is_a_fallback_too(self) -> None:
        choice = choose_candidate(FakeChooser(error=KeyError("x")), candidates(), context())
        self.assertIsNone(choice.choice)
        self.assertIn("KeyError", choice.fallback_reason)


if __name__ == "__main__":
    unittest.main()
