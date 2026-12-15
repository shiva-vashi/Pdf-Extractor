import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pdf_extractor.config import Settings
from pdf_extractor.core.exceptions import ConfigError


def base_config() -> dict:  # type: ignore[type-arg]
    return json.loads(Path(__file__).resolve().parents[1].joinpath("config.json").read_text("utf-8"))


class SettingsLoadTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, name: str, data: dict) -> None:  # type: ignore[type-arg]
        (self.root / name).write_text(json.dumps(data), encoding="utf-8")

    def test_committed_config_loads_with_llm_off(self) -> None:
        self.write("config.json", base_config())
        s = Settings.load(root=self.root)
        self.assertFalse(s.llm.enabled)
        self.assertEqual(s.llm.provider, "ollama")
        self.assertEqual(s.extractors, ("pymupdf", "pdfplumber", "pypdf"))
        self.assertEqual(s.output_dir, self.root / ".output")
        self.assertAlmostEqual(sum(s.scoring.weights.values()), 1.0)

    def test_local_file_overrides_single_keys(self) -> None:
        self.write("config.json", base_config())
        self.write("config.local.json", {"output_dir": str(self.root / "elsewhere"), "llm": {"enabled": True}})
        s = Settings.load(root=self.root)
        self.assertEqual(s.output_dir, self.root / "elsewhere")
        self.assertTrue(s.llm.enabled)
        self.assertEqual(s.llm.model, "qwen3:14b")  # untouched keys keep their values

    def test_committed_config_keeps_everything_under_dot_output(self) -> None:
        self.write("config.json", base_config())
        s = Settings.load(root=self.root)
        out = self.root / ".output"
        self.assertEqual((s.input_dir, s.output_dir, s.log_dir, s.ocr.tessdata_dir),
                         (out / "pdfs", out, out / "logs", out / "tessdata"))

    def test_input_dir_from_local_file_resolves_like_other_paths(self) -> None:
        self.write("config.json", base_config())
        self.write("config.local.json", {"input_dir": "pdfs"})
        self.assertEqual(Settings.load(root=self.root).input_dir, self.root / "pdfs")
        self.write("config.local.json", {"input_dir": str(self.root / "abs")})
        self.assertEqual(Settings.load(root=self.root).input_dir, self.root / "abs")

    def test_input_dir_must_be_a_path_or_null(self) -> None:
        data = base_config()
        data["input_dir"] = 5
        self.write("config.json", data)
        with self.assertRaisesRegex(ConfigError, "input_dir"):
            Settings.load(root=self.root)

    def test_workers_zero_means_one_per_cpu_core(self) -> None:
        self.write("config.json", base_config())
        with mock.patch("pdf_extractor.config.settings.os.cpu_count", return_value=12):
            self.assertEqual(Settings.load(root=self.root).workers, 12)
        self.write("config.local.json", {"workers": 3})
        self.assertEqual(Settings.load(root=self.root).workers, 3)

    def test_workers_must_be_zero_or_more(self) -> None:
        data = base_config()
        data["workers"] = -1
        self.write("config.json", data)
        with self.assertRaisesRegex(ConfigError, "workers"):
            Settings.load(root=self.root)

    def test_home_directory_is_expanded_in_paths(self) -> None:
        self.write("config.json", base_config())
        self.write("config.local.json", {"output_dir": "~/extracted"})
        self.assertEqual(Settings.load(root=self.root).output_dir, Path.home() / "extracted")

    def test_combine_is_off_by_default_and_validated(self) -> None:
        self.write("config.json", base_config())
        self.assertFalse(Settings.load(root=self.root).combine.enabled)
        self.write("config.local.json", {"combine": {"enabled": True}})
        self.assertTrue(Settings.load(root=self.root).combine.enabled)
        for bad, message in (({"enabled": "yes"}, "combine.enabled"), (True, "combine must be an object")):
            self.write("config.local.json", {"combine": bad})
            with self.assertRaisesRegex(ConfigError, message):
                Settings.load(root=self.root)

    def test_docx_is_off_by_default_and_validated(self) -> None:
        self.write("config.json", base_config())
        self.assertFalse(Settings.load(root=self.root).docx.enabled)
        for bad, message in (({"enabled": 1}, "docx.enabled"), ([], "docx must be an object")):
            self.write("config.local.json", {"docx": bad})
            with self.assertRaisesRegex(ConfigError, message):
                Settings.load(root=self.root)

    def test_a_config_from_before_the_pdf_writer_was_removed_still_loads(self) -> None:
        self.write("config.json", {**base_config(), "pdf": {"enabled": True, "fonts_dir": None}})
        self.assertFalse(hasattr(Settings.load(root=self.root), "pdf"))

    def test_ocr_settings_load_and_validate(self) -> None:
        self.write("config.json", base_config())
        self.write("config.local.json", {"ocr": {"tessdata_dir": "tess"}})
        ocr = Settings.load(root=self.root).ocr
        self.assertTrue(ocr.enabled)
        self.assertEqual((ocr.languages, ocr.dpi, ocr.tessdata_dir), ("Latin+Devanagari", 300, self.root / "tess"))
        for key, bad in (("dpi", 10), ("languages", "+"), ("enabled", "yes"), ("tessdata_dir", 3),
                         ("iast_fixes", None)):
            data = base_config()
            data["ocr"][key] = bad
            self.write("config.json", data)
            self.write("config.local.json", {})
            with self.assertRaisesRegex(ConfigError, f"ocr.{key}", msg=key):
                Settings.load(root=self.root)
        data = base_config()
        data["ocr"] = []
        self.write("config.json", data)
        with self.assertRaisesRegex(ConfigError, "ocr must be an object"):
            Settings.load(root=self.root)

    def test_missing_config_file_is_a_config_error(self) -> None:
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_missing_key_is_named(self) -> None:
        data = base_config()
        del data["min_text_chars"]
        self.write("config.json", data)
        with self.assertRaisesRegex(ConfigError, "min_text_chars"):
            Settings.load(root=self.root)

    def test_unknown_extractor_is_rejected(self) -> None:
        data = base_config()
        data["extractors"]["enabled"] = ["pymupdf", "tesseract"]
        self.write("config.json", data)
        with self.assertRaisesRegex(ConfigError, "tesseract"):
            Settings.load(root=self.root)

    def test_duplicate_or_empty_extractor_list_is_rejected(self) -> None:
        data = base_config()
        data["extractors"]["enabled"] = ["pymupdf", "pymupdf"]
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)
        data["extractors"]["enabled"] = []
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_weights_must_name_exactly_the_three_components(self) -> None:
        data = base_config()
        data["scoring"]["weights"] = {"script_validity": 1.0}
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_negative_or_all_zero_weights_are_rejected(self) -> None:
        data = base_config()
        data["scoring"]["weights"]["agreement"] = -0.1
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)
        data["scoring"]["weights"] = {"script_validity": 0, "completeness": 0, "agreement": 0}
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_conflict_threshold_must_be_a_fraction(self) -> None:
        data = base_config()
        data["scoring"]["conflict_threshold"] = 1.5
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_llm_provider_must_be_ollama(self) -> None:
        data = base_config()
        data["llm"]["provider"] = "openai"
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_llm_flags_must_be_booleans(self) -> None:
        data = base_config()
        data["llm"]["enabled"] = "no"
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)
        data = base_config()
        data["llm"]["only_on_conflict"] = 1
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_timeout_and_min_chars_are_checked(self) -> None:
        data = base_config()
        data["llm"]["timeout_seconds"] = 0
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)
        data = base_config()
        data["min_text_chars"] = -1
        self.write("config.json", data)
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_progress_log_percent_loads_and_is_validated(self) -> None:
        self.write("config.json", base_config())
        self.assertEqual(Settings.load(root=self.root).progress_log_percent, 5.0)
        for good in (0, 2.5, 100):
            with self.subTest(value=good):
                self.write("config.json", {**base_config(), "progress_log_percent": good})
                self.assertEqual(Settings.load(root=self.root).progress_log_percent, float(good))
        for bad in (-1, 101, True, "5", None):
            with self.subTest(value=bad):
                self.write("config.json", {**base_config(), "progress_log_percent": bad})
                with self.assertRaisesRegex(ConfigError, "progress_log_percent"):
                    Settings.load(root=self.root)

    def test_config_json_that_is_not_an_object_is_rejected(self) -> None:
        (self.root / "config.json").write_text("[1, 2]", encoding="utf-8")
        with self.assertRaises(ConfigError):
            Settings.load(root=self.root)

    def test_explicit_config_path_is_used(self) -> None:
        other = self.root / "other.json"
        other.write_text(json.dumps(base_config()), encoding="utf-8")
        s = Settings.load(root=self.root, config_path=other)
        self.assertEqual(s.min_text_chars, 20)


if __name__ == "__main__":
    unittest.main()
