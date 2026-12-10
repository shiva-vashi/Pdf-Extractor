"""Tesseract language files (`<name>.traineddata`): downloaded from the official tessdata_best repository the first
time a run needs one that `tessdata_dir` doesn't have."""

from __future__ import annotations

import os
import shutil
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from pdf_extractor.core.exceptions import PdfError

BASE_URL = "https://github.com/tesseract-ocr/tessdata_best/raw/main/"
TIMEOUT_SECONDS = 60


def model_url(language: str) -> str:
    """Script models (capitalized: Latin, Devanagari) live in script/, language models (eng, san) at the top."""
    folder = "script/" if language[:1].isupper() else ""
    return f"{BASE_URL}{folder}{language}.traineddata"


def missing_models(folder: Path, languages: str) -> list[str]:
    return [lang for lang in languages.split("+") if not (folder / f"{lang}.traineddata").is_file()]


def download_missing(folder: Path, languages: str,
                     on_download: Callable[[str, str, int, float], None] | None = None) -> list[str]:
    """Download each language file missing from `folder` (created if needed). Returns the languages downloaded.
    `on_download(language, url, bytes, ms)` is called after each one. Raises PdfError when a download fails."""
    missing = missing_models(folder, languages)
    if missing:
        folder.mkdir(parents=True, exist_ok=True)
    for lang in missing:
        url = model_url(lang)
        target = folder / f"{lang}.traineddata"
        part = target.with_name(target.name + ".part")
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out)
            # Renamed only once complete, so an interrupted download never leaves a broken model behind.
            os.replace(part, target)
        except OSError as exc:  # network errors (URLError, HTTPError) are OSErrors too
            part.unlink(missing_ok=True)
            raise PdfError(f"couldn't download the OCR language file {lang}.traineddata from {url} ({exc}); "
                           f"download it into {folder} yourself") from exc
        if on_download:
            on_download(lang, url, target.stat().st_size, (time.perf_counter() - started) * 1000)
    return missing
