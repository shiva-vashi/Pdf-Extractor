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
    width, height, samples = 1628, 2530, b"\x00\x00"  # a book page at 300 dpi; the fake image ignores the bytes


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
    lines: list[tuple[tuple[int, int, int, int], str]] = []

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

    def GetIterator(self) -> dict[int, list[mock.Mock]]:
        blocks = [mock.Mock(**{"BoundingBox.return_value": box}) for box in _Api.boxes]
        lines = [mock.Mock(**{"BoundingBox.return_value": box, "GetUTF8Text.return_value": text})
                 for box, text in _Api.lines]
        return {_RIL.BLOCK: blocks, _RIL.TEXTLINE: lines}


_PSM = types.SimpleNamespace(AUTO=3, SINGLE_COLUMN=4)
_RIL = types.SimpleNamespace(BLOCK=2, TEXTLINE=4)
_DRAW = mock.Mock()


def fake_modules(pages: int = 40) -> dict[str, types.ModuleType]:
    pymupdf = types.ModuleType("pymupdf")
    pymupdf.open = lambda path: _Doc(pages)  # type: ignore[attr-defined]
    pymupdf.csGRAY = object()  # type: ignore[attr-defined]
    tesserocr = types.ModuleType("tesserocr")
    tesserocr.PyTessBaseAPI = _Api  # type: ignore[attr-defined]
    tesserocr.PSM = _PSM  # type: ignore[attr-defined]
    tesserocr.RIL = _RIL  # type: ignore[attr-defined]
    tesserocr.iterate_level = lambda iterator, level: iterator[level]  # type: ignore[attr-defined]
    pil = types.ModuleType("PIL")
    image = types.ModuleType("PIL.Image")
    image.frombytes = lambda mode, size, data: object()  # type: ignore[attr-defined]
    pil.Image = image  # type: ignore[attr-defined]
    draw = types.ModuleType("PIL.ImageDraw")
    draw.Draw = _DRAW  # type: ignore[attr-defined]
    pil.ImageDraw = draw  # type: ignore[attr-defined]
    return {"pymupdf": pymupdf, "tesserocr": tesserocr, "PIL": pil, "PIL.Image": image, "PIL.ImageDraw": draw}


class TesseractOcrTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tessdata = Path(self._tmp.name)
        for lang in ("Latin", "Devanagari"):
            (self.tessdata / f"{lang}.traineddata").write_bytes(b"x")
        _Api.count = 0
        _Api.layouts = {}
        _Api.boxes = []
        _Api.lines = []

    def tearDown(self) -> None:
        self._tmp.cleanup()
        _Api.layouts = {}
        _Api.boxes = []
        _Api.lines = []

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
        # The automatic layout put (c), (d) and the page number in a column of their own, in the middle of item (b).
        _Api.layouts = {
            _PSM.AUTO: "(a)\n\nThe first reason\n\n(b) The second reason\n\n(c)\n\n(d)\n\n12\n\n"
                       "The third reason\n\nThe fourth reason",
            _PSM.SINGLE_COLUMN: "(a) The first reason\n(b) The second reason\n"
                                "(c) The third reason\n(d) The fourth reason\n12",
        }
        read = self.run_engine(self.engine(), [1])[1]
        self.assertEqual(read.text, _Api.layouts[_PSM.SINGLE_COLUMN])
        self.assertEqual(read.confidence, 0.8)  # the confidence of the reading kept

    def test_one_column_reading_is_kept_only_when_it_detaches_fewer_labels(self) -> None:
        _Api.layouts = {_PSM.AUTO: "(1)\n\nOne\n\n(2)\n\nTwo", _PSM.SINGLE_COLUMN: "(1)\nOne\n(2)\nTwo"}
        self.assertEqual(self.run_engine(self.engine(), [1])[1].text, _Api.layouts[_PSM.AUTO])

    def test_detached_labels_counts_only_lines_that_are_just_a_label(self) -> None:
        text = "(a)\n (iv) \n3)\n(12)\n(209)\n(a) The first reason\nverse (209)\n(word)"
        self.assertEqual(tess.detached_labels(text), 4)

    def test_labels_dropped_from_an_indented_list_are_recovered_from_one_column(self) -> None:
        # At 300 dpi: the numbers 1. and 2. vanished and every item block starts 60 pixels in from the text edge.
        _Api.boxes = [(672, 106, 951, 138), (235, 498, 1451, 775), (235, 978, 1451, 1303), (178, 2295, 686, 2340)]
        _Api.layouts = {_PSM.AUTO: "Two points\n\nThe first point - Its text,\n\nThe second point - Its text",
                        _PSM.SINGLE_COLUMN: "Two points\n\n1. The first point - Its text,\n\n2. The second point - Its text"}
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
            "indented item blocks": (page + [(235, 498, 1451, 775)], True),
            "an indented line or two (a verse)": (page + [(295, 254, 868, 301)], False),
            "labels in a narrow column": (page + [(179, 963, 225, 997)], True),
            "no blocks": ([], False),
        }
        for name, (blocks, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(tess.looks_like_hanging_list(blocks, width, height), expected)

    def test_ornament_lines(self) -> None:
        width, height = 1628, 2530
        text = ((176, 1000, 1450, 1045), "An ordinary line of the page's text, set full width.")
        cases = {
            "a divider read as junk": ([((669, 2304, 959, 2321), "~ — N -")], True),
            "a divider read as a few letters": ([((784, 1949, 843, 1962), "KGRS")], True),
            "the running header": ([((672, 106, 951, 138), "Book")], False),
            "a centred heading": ([((600, 500, 1028, 545), "The Title of a Chapter")], False),
            "an invocation in Devanagari": ([((760, 500, 868, 545), "॥ ॐ ॥")], False),
            "a verse range": ([((740, 600, 888, 640), "(117-119)")], False),
            "a phone number": ([((620, 700, 1008, 740), "Tel.: +91 22 1234")], False),
            "quotation marks next to a line": ([((780, 1050, 850, 1060), ", ,")], False),
        }
        for name, (lines, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(bool(tess.ornament_boxes(lines + [text], width, height)), expected)
        x0, y0, x1, y1 = tess.ornament_boxes([((669, 2304, 959, 2321), "~")], width, height)[0]
        self.assertTrue(x0 < 669 and y0 < 2304 and x1 > 959 and y1 > 2321)  # whited out with a margin

    def test_a_page_with_an_ornament_is_read_again_with_it_whited_out(self) -> None:
        _Api.lines = [((669, 2304, 959, 2321), "~ — N -")]
        _DRAW.reset_mock()
        self.assertEqual(self.run_engine(self.engine(), [1])[1].text, "page 2 ṣ")  # the second reading
        _DRAW.return_value.rectangle.assert_called_once()
        _Api.lines = []
        _Api.count = 0
        self.assertEqual(self.run_engine(self.engine(), [1])[1].text, "page 1 ṣ")  # no ornament: read once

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
