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
    """A fake PyTessBaseAPI: page N reads as "page N ş" with confidence 90."""

    count = 0

    def __init__(self, path: str, lang: str) -> None:
        self.path, self.lang = path, lang

    def End(self) -> None:
        return None

    def SetImage(self, image: object) -> None:
        _Api.count += 1

    def GetUTF8Text(self) -> str:
        return f"page {_Api.count} ş"

    def MeanTextConf(self) -> int:
        return 90


def fake_modules(pages: int = 40) -> dict[str, types.ModuleType]:
    pymupdf = types.ModuleType("pymupdf")
    pymupdf.open = lambda path: _Doc(pages)  # type: ignore[attr-defined]
    pymupdf.csGRAY = object()  # type: ignore[attr-defined]
    tesserocr = types.ModuleType("tesserocr")
    tesserocr.PyTessBaseAPI = _Api  # type: ignore[attr-defined]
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

    def tearDown(self) -> None:
        self._tmp.cleanup()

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
