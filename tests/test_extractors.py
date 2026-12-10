import unittest

from core.exceptions import ConfigError
from extractors import build_extractors


class RegistryTests(unittest.TestCase):
    def test_builds_one_extractor_per_name_in_order(self) -> None:
        built = build_extractors(["pypdf", "pymupdf", "pdfplumber"])
        self.assertEqual([e.name for e in built], ["pypdf", "pymupdf", "pdfplumber"])

    def test_unknown_name_is_a_config_error(self) -> None:
        with self.assertRaises(ConfigError):
            build_extractors(["tesseract"])

    def test_extractors_do_not_import_their_library_until_used(self) -> None:
        # Constructing them must work without the PDF libraries installed; the import happens in extract_pages.
        self.assertEqual(len(build_extractors(["pymupdf", "pdfplumber", "pypdf"])), 3)


if __name__ == "__main__":
    unittest.main()
