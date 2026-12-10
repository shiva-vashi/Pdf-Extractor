import io
import os
import sys
import tempfile
import types
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from pdf_extractor.ocr import tessdata
from pdf_extractor.ocr import tesseract as tess
from pdf_extractor.config import OcrSettings
from pdf_extractor.core.exceptions import PdfError
from pdf_extractor.ocr import build_ocr


class _Pix:
    width, height, samples = 2, 1, b"\x00\x00"


class _Page:
    def get_pixmap(self, dpi: int, colorspace: object) -> _Pix:
        return _Pix()


class _Doc:
    def __init__(self, pages: int) -> None:
        self.pages = [_Page() for _ in range(pages)]

    def __getitem__(self, index: int) -> _Page:
        return self.pages[index]

    def close(self) -> None:
        return None


class _Api:
    """A fake PyTessBaseAPI: page N reads as "page N ş" with confidence 90, or as `layouts[psm]` when set. Its
    layout is the text blocks in `boxes`."""

    count = 0
    layouts: dict[int, str] = {}
    boxes: list[tuple[int, int, int, int]] = []

    def __init__(self, path: str, lang: str) -> None:
        self.path, self.lang, self.psm = path, lang, _PSM.AUTO

    def End(self) -> None:
        return None

    def SetPageSegMode(self, psm: int) -> None:
        self.psm = psm

    def SetImage(self, image: object) -> None:
        _Api.count += 1

    def GetUTF8Text(self) -> str:
        return _Api.layouts.get(self.psm, f"page {_Api.count} ş")

    def MeanTextConf(self) -> int:
        return 90 if self.psm == _PSM.AUTO else 80

    def GetIterator(self) -> list[mock.Mock]:
        return [mock.Mock(**{"BoundingBox.return_value": box}) for box in _Api.boxes]


_PSM = types.SimpleNamespace(AUTO=3, SINGLE_COLUMN=4)


def fake_modules(pages: int = 40) -> dict[str, types.ModuleType]:
    pymupdf = types.ModuleType("pymupdf")
    pymupdf.open = lambda path: _Doc(pages)  # type: ignore[attr-defined]
    pymupdf.csGRAY = object()  # type: ignore[attr-defined]
    tesserocr = types.ModuleType("tesserocr")
    tesserocr.PyTessBaseAPI = _Api  # type: ignore[attr-defined]
    tesserocr.PSM = _PSM  # type: ignore[attr-defined]
    tesserocr.RIL = types.SimpleNamespace(BLOCK=2)  # type: ignore[attr-defined]
    tesserocr.iterate_level = lambda iterator, level: iterator  # type: ignore[attr-defined]
    pil = types.ModuleType("PIL")
    image = types.ModuleType("PIL.Image")
    image.frombytes = lambda mode, size, data: object()  # type: ignore[attr-defined]
    pil.Image = image  # type: ignore[attr-defined]
    return {"pymupdf": pymupdf, "tesserocr": tesserocr, "PIL": pil, "PIL.Image": image}


class TesseractOcrTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tessdata = Path(self._tmp.name)
        for lang in ("Latin", "Devanagari"):
            (self.tessdata / f"{lang}.traineddata").write_bytes(b"x")
        _Api.count = 0
        _Api.layouts = {}
        _Api.boxes = []

    def tearDown(self) -> None:
        self._tmp.cleanup()
        _Api.layouts = {}
        _Api.boxes = []

    def engine(self, workers: int = 1, iast: bool = True, tessdata: Path | None = None) -> tess.TesseractOcr:
        return tess.TesseractOcr("Latin+Devanagari", tessdata or self.tessdata, 300, iast, workers)

    def run_engine(self, engine: tess.TesseractOcr, pages: list[int]) -> dict:  # type: ignore[type-arg]
        with mock.patch.dict(sys.modules, fake_modules()), \
                mock.patch.object(tess, "ProcessPoolExecutor", ThreadPoolExecutor):
            return dict(engine.ocr_pages(Path("book.pdf"), pages))

    def test_reads_every_page_asked_for_with_confidence_and_iast_fixes(self) -> None:
        read = self.run_engine(self.engine(), [3, 1])
        self.assertEqual(sorted(read), [1, 3])
        self.assertEqual({r.text[-1] for r in read.values()}, {"ṣ"})  # ş mapped to IAST ṣ
        self.assertEqual({r.confidence for r in read.values()}, {0.9})

    def test_iast_fixes_can_be_turned_off(self) -> None:
        read = self.run_engine(self.engine(iast=False), [1])
        self.assertTrue(read[1].text.endswith("ş"))

    def test_list_labels_moved_off_their_items_are_read_again_as_one_column(self) -> None:
        # Page 324 of the Vivekacudamani: the automatic layout put (c), (d) and the page number in a column of
        # their own, in the middle of item (b).
        _Api.layouts = {
            _PSM.AUTO: "(a)\n\nSince it has conditionings\n\n(b) Since it is a modification\n\n(c)\n\n(d)\n\n310\n\n"
                       "Since it manifests\n\nSince it is the assemblage",
            _PSM.SINGLE_COLUMN: "(a) Since it has conditionings\n(b) Since it is a modification\n"
                                "(c) Since it manifests\n(d) Since it is the assemblage\n310",
        }
        read = self.run_engine(self.engine(), [1])[1]
        self.assertEqual(read.text, _Api.layouts[_PSM.SINGLE_COLUMN])
        self.assertEqual(read.confidence, 0.8)  # the confidence of the reading kept

    def test_one_column_reading_is_kept_only_when_it_detaches_fewer_labels(self) -> None:
        _Api.layouts = {_PSM.AUTO: "(1)\n\nOne\n\n(2)\n\nTwo", _PSM.SINGLE_COLUMN: "(1)\nOne\n(2)\nTwo"}
        self.assertEqual(self.run_engine(self.engine(), [1])[1].text, _Api.layouts[_PSM.AUTO])

    def test_detached_labels_counts_only_lines_that_are_just_a_label(self) -> None:
        text = "(a)\n (iv) \n3)\n(12)\n(209)\n(a) Since it has\nverse (209)\n(word)"
        self.assertEqual(tess.detached_labels(text), 4)

    def test_labels_dropped_from_an_indented_list_are_recovered_from_one_column(self) -> None:
        # Vivekacudamani p. 338 at 300 dpi: the numbers 1. to 7. vanished and every item block starts 60 pixels in.
        _Api.boxes = [(672, 106, 951, 138), (235, 498, 1451, 775), (235, 978, 1451, 1303), (178, 2295, 686, 2340)]
        _Api.layouts = {_PSM.AUTO: "Its nature\n\nOf infinite Knowledge - That,\n\nEver effulgent - Illumining",
                        _PSM.SINGLE_COLUMN: "Its nature\n\n1. Of infinite Knowledge - That,\n\n2. Ever effulgent - Illumining"}
        self.assertEqual(self.run_engine(self.engine(), [1])[1].text, _Api.layouts[_PSM.SINGLE_COLUMN])
        _Api.boxes = []  # an ordinary page isn't read twice
        self.assertEqual(self.run_engine(self.engine(), [1])[1].text, _Api.layouts[_PSM.AUTO])

    def test_hanging_list_layout(self) -> None:
        width, height = 1628, 2530
        page = [(672, 106, 951, 138), (177, 258, 1450, 418), (176, 925, 1450, 1084)]
        verso_number = (173, 2391, 229, 2419)
        cases = {
            "ordinary page": (page, False),
            "page number at the foot of a verso": (page + [verso_number], False),
            "indented item blocks (p. 338)": (page + [(235, 498, 1451, 775)], True),
            "an indented line or two (a verse)": (page + [(295, 254, 868, 301)], False),
            "labels in a narrow column (p. 324)": (page + [(179, 963, 225, 997)], True),
            "no blocks": ([], False),
        }
        for name, (blocks, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(tess.looks_like_hanging_list(blocks, width, height), expected)

    def test_parallel_workers_return_every_page(self) -> None:
        read = self.run_engine(self.engine(workers=4), list(range(1, 21)))
        self.assertEqual(sorted(read), list(range(1, 21)))

    def test_no_pages_needs_nothing(self) -> None:
        self.assertEqual(list(self.engine(tessdata=Path("does-not-exist")).ocr_pages(Path("b.pdf"), [])), [])

    def test_missing_language_file_is_downloaded_into_tessdata_dir_and_logged(self) -> None:
        (self.tessdata / "Devanagari.traineddata").unlink()
        ctx = mock.Mock()
        engine = tess.TesseractOcr("Latin+Devanagari", self.tessdata, 300, True, 1, ctx)
        with mock.patch.object(tessdata.urllib.request, "urlopen", return_value=io.BytesIO(b"model")) as urlopen:
            self.assertEqual(len(self.run_engine(engine, [1])), 1)
            self.run_engine(engine, [2])  # already there: not downloaded again
        urlopen.assert_called_once()
        self.assertEqual(urlopen.call_args.args[0], tessdata.BASE_URL + "script/Devanagari.traineddata")
        self.assertEqual((self.tessdata / "Devanagari.traineddata").read_bytes(), b"model")
        self.assertEqual(ctx.info.call_args.args[0], "ocr.download")

    def test_language_models_come_from_the_top_folder_and_the_folder_is_created(self) -> None:
        folder = self.tessdata / "new" / "tessdata"
        with mock.patch.object(tessdata.urllib.request, "urlopen",
                               side_effect=lambda *args, **kwargs: io.BytesIO(b"m")) as urlopen:
            self.assertEqual(tessdata.download_missing(folder, "eng+Latin"), ["eng", "Latin"])
        self.assertEqual([c.args[0] for c in urlopen.call_args_list],
                         [tessdata.BASE_URL + "eng.traineddata", tessdata.BASE_URL + "script/Latin.traineddata"])

    def test_failed_download_is_a_pdf_error_and_leaves_no_partial_file(self) -> None:
        (self.tessdata / "Devanagari.traineddata").unlink()
        failure = urllib.error.URLError("no network")
        with mock.patch.object(tessdata.urllib.request, "urlopen", side_effect=failure), \
                self.assertRaisesRegex(PdfError, "couldn't download .*Devanagari.traineddata"):
            self.run_engine(self.engine(), [1])
        self.assertEqual(sorted(p.name for p in self.tessdata.iterdir()), ["Latin.traineddata"])

    def test_tessdata_comes_from_the_environment_when_not_configured(self) -> None:
        engine = tess.TesseractOcr("Latin+Devanagari", None, 300, True, 1)
        with mock.patch.dict(os.environ, {"TESSDATA_PREFIX": str(self.tessdata)}):
            self.assertEqual(len(self.run_engine(engine, [1])), 1)
            # A folder named only by TESSDATA_PREFIX belongs to another Tesseract: nothing is downloaded into it.
            (self.tessdata / "Devanagari.traineddata").unlink()
            with mock.patch.object(tessdata.urllib.request, "urlopen") as urlopen, \
                    self.assertRaisesRegex(PdfError, "missing in .*Devanagari.traineddata"):
                self.run_engine(engine, [1])
            urlopen.assert_not_called()
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(PdfError, "tessdata_dir"):
            list(engine.ocr_pages(Path("b.pdf"), [1]))

    def test_engine_errors_become_pdf_errors(self) -> None:
        modules = fake_modules()
        modules["tesserocr"].PyTessBaseAPI = mock.Mock(side_effect=RuntimeError("bad model"))  # type: ignore[attr-defined]
        with mock.patch.dict(sys.modules, modules), self.assertRaisesRegex(PdfError, "bad model"):
            list(self.engine().ocr_pages(Path("book.pdf"), [1]))

    def test_build_ocr_follows_the_enabled_setting(self) -> None:
        settings = OcrSettings(enabled=False, languages="eng", tessdata_dir=None, dpi=300, iast_fixes=True)
        self.assertIsNone(build_ocr(settings, 4))
        engine = build_ocr(OcrSettings(True, "Latin+Devanagari", self.tessdata, 200, False), 4)
        assert isinstance(engine, tess.TesseractOcr)
        self.assertEqual((engine.languages, engine.dpi, engine.workers), ("Latin+Devanagari", 200, 4))


if __name__ == "__main__":
    unittest.main()
