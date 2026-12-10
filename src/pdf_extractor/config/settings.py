"""Settings for the extractor: config.json, with config.local.json (gitignored, machine paths) on top.

Every key is required in config.json, so no value is hard-coded here. config.local.json may override any of
them, one section or key at a time.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pdf_extractor.core.exceptions import ConfigError
from pdf_extractor.utilities.files import read_json

ROOT = Path(__file__).resolve().parents[3]  # the project root: src/pdf_extractor/config/settings.py
CONFIG_FILE = "config.json"
LOCAL_CONFIG_FILE = "config.local.json"

KNOWN_EXTRACTORS = ("pymupdf", "pdfplumber", "pypdf")
SCORE_COMPONENTS = ("script_validity", "completeness", "agreement")
LLM_PROVIDERS = ("ollama",)


@dataclass(frozen=True)
class ScoringSettings:
    weights: dict[str, float]
    conflict_threshold: float


@dataclass(frozen=True)
class LlmSettings:
    enabled: bool
    provider: str
    host: str
    model: str
    timeout_seconds: float
    only_on_conflict: bool  # True: ask only when the candidates disagree; False: ask on every page with 2+ candidates


@dataclass(frozen=True)
class OcrSettings:
    enabled: bool
    languages: str              # Tesseract languages joined with "+", e.g. "Latin+Devanagari"
    tessdata_dir: Path | None   # folder with <language>.traineddata; None: the TESSDATA_PREFIX environment variable
    dpi: int
    iast_fixes: bool            # map ş, ņ, ţ ... (misread IAST) to ṣ, ṇ, ṭ ...


@dataclass(frozen=True)
class CombineSettings:
    enabled: bool  # write <book_id>/combined.txt from the page files at the end of each book


@dataclass(frozen=True)
class DocxSettings:
    enabled: bool  # write <book_id>/<book_id>.docx from combined.txt, page per page (also writes combined.txt)


@dataclass(frozen=True)
class HtmlSettings:
    enabled: bool  # write <book_id>/<book_id>.html from combined.txt, printable to PDF (also writes combined.txt)


@dataclass(frozen=True)
class PdfSettings:
    enabled: bool  # write <book_id>/<book_id>.pdf from combined.txt, page per page (also writes combined.txt)
    fonts_dir: Path | None  # where pala*.ttf and Nirmala.ttc are; None means Windows' font folder


@dataclass(frozen=True)
class Settings:
    input_dir: Path | None  # PDFs to read when the command line names none; None means paths are required
    output_dir: Path
    log_dir: Path
    min_text_chars: int
    workers: int  # processes an extractor may use for one book; 0 in the config means one per CPU core
    extractors: tuple[str, ...]
    scoring: ScoringSettings
    ocr: OcrSettings
    combine: CombineSettings
    docx: DocxSettings
    html: HtmlSettings
    pdf: PdfSettings
    llm: LlmSettings
    root: Path = field(default=ROOT, repr=False)

    @classmethod
    def load(cls, root: Path | None = None, config_path: Path | None = None) -> Settings:
        """Read config.json (or `config_path`) and config.local.json from the project root, then validate."""
        base = root or ROOT
        path = config_path or base / CONFIG_FILE
        data = read_json(path, default=None)
        if not isinstance(data, dict):
            raise ConfigError(f"{path} is missing or isn't a JSON object")
        local = read_json(base / LOCAL_CONFIG_FILE, default={})
        if not isinstance(local, dict):
            raise ConfigError(f"{LOCAL_CONFIG_FILE} isn't a JSON object")
        merged = _merge(data, local)
        return cls.from_dict(merged, base)

    @classmethod
    def from_dict(cls, data: dict[str, Any], base: Path) -> Settings:
        required = ("input_dir", "output_dir", "log_dir", "min_text_chars", "workers", "extractors", "scoring", "ocr",
                    "combine", "docx", "html", "pdf", "llm")
        missing = [k for k in required if k not in data]
        if missing:
            raise ConfigError(f"config is missing: {', '.join(missing)}")

        extractors = _extractor_names(data["extractors"])
        scoring = _scoring(data["scoring"])
        llm = _llm(data["llm"])
        min_chars = data["min_text_chars"]
        if not isinstance(min_chars, int) or isinstance(min_chars, bool) or min_chars < 0:
            raise ConfigError("min_text_chars must be a whole number, 0 or more")

        return cls(
            input_dir=_optional_path(data["input_dir"], base),
            output_dir=_path(data["output_dir"], base),
            log_dir=_path(data["log_dir"], base),
            min_text_chars=min_chars,
            workers=_workers(data["workers"]),
            extractors=extractors,
            scoring=scoring,
            ocr=_ocr(data["ocr"], base),
            combine=_combine(data["combine"]),
            docx=_docx(data["docx"]),
            html=_html(data["html"]),
            pdf=_pdf(data["pdf"], base),
            llm=llm,
            root=base,
        )


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _path(value: Any, base: Path) -> Path:
    if not isinstance(value, str) or not value:
        raise ConfigError("output_dir and log_dir must be non-empty paths")
    path = Path(os.path.expanduser(os.path.expandvars(value)))
    return path if path.is_absolute() else base / path


def _workers(value: Any) -> int:
    """workers: 0 for one per CPU core, otherwise that many processes (1 turns parallel reading off)."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ConfigError("workers must be a whole number, 0 (one per CPU core) or more")
    return value or (os.cpu_count() or 1)


def _optional_path(value: Any, base: Path) -> Path | None:
    """input_dir: null (or an empty string) for none, otherwise a path like output_dir."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ConfigError("input_dir must be a path or null")
    return _path(value, base)


def _extractor_names(value: Any) -> tuple[str, ...]:
    if not isinstance(value, dict) or not isinstance(value.get("enabled"), list):
        raise ConfigError("extractors.enabled must be a list of extractor names")
    names = tuple(value["enabled"])
    if not names:
        raise ConfigError("extractors.enabled must name at least one extractor")
    unknown = [n for n in names if n not in KNOWN_EXTRACTORS]
    if unknown:
        raise ConfigError(f"unknown extractors: {', '.join(map(str, unknown))}")
    if len(set(names)) != len(names):
        raise ConfigError("extractors.enabled lists an extractor twice")
    return names


def _scoring(value: Any) -> ScoringSettings:
    if not isinstance(value, dict) or not isinstance(value.get("weights"), dict):
        raise ConfigError("scoring.weights must be an object")
    weights = value["weights"]
    if set(weights) != set(SCORE_COMPONENTS):
        raise ConfigError(f"scoring.weights must have exactly: {', '.join(SCORE_COMPONENTS)}")
    clean: dict[str, float] = {}
    for name in SCORE_COMPONENTS:
        w = weights[name]
        if not isinstance(w, (int, float)) or isinstance(w, bool) or w < 0:
            raise ConfigError(f"scoring.weights.{name} must be a number, 0 or more")
        clean[name] = float(w)
    if sum(clean.values()) <= 0:
        raise ConfigError("scoring.weights must add up to more than 0")
    threshold = value.get("conflict_threshold")
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not 0 <= threshold <= 1:
        raise ConfigError("scoring.conflict_threshold must be a number from 0 to 1")
    return ScoringSettings(weights=clean, conflict_threshold=float(threshold))


def _ocr(value: Any, base: Path) -> OcrSettings:
    if not isinstance(value, dict):
        raise ConfigError("ocr must be an object")
    enabled, iast = value.get("enabled"), value.get("iast_fixes")
    if not isinstance(enabled, bool):
        raise ConfigError("ocr.enabled must be true or false")
    if not isinstance(iast, bool):
        raise ConfigError("ocr.iast_fixes must be true or false")
    languages = value.get("languages")
    if not isinstance(languages, str) or not languages.strip("+ "):
        raise ConfigError("ocr.languages must name Tesseract languages, e.g. Latin+Devanagari")
    dpi = value.get("dpi")
    if not isinstance(dpi, int) or isinstance(dpi, bool) or not 72 <= dpi <= 1200:
        raise ConfigError("ocr.dpi must be a whole number from 72 to 1200")
    tessdata = value.get("tessdata_dir")
    if tessdata is not None and not isinstance(tessdata, str):
        raise ConfigError("ocr.tessdata_dir must be a path or null")
    return OcrSettings(enabled=enabled, languages=languages.replace(" ", ""),
                       tessdata_dir=_path(tessdata, base) if tessdata else None, dpi=dpi, iast_fixes=iast)


def _combine(value: Any) -> CombineSettings:
    if not isinstance(value, dict):
        raise ConfigError("combine must be an object")
    enabled = value.get("enabled")
    if not isinstance(enabled, bool):
        raise ConfigError("combine.enabled must be true or false")
    return CombineSettings(enabled=enabled)


def _docx(value: Any) -> DocxSettings:
    if not isinstance(value, dict):
        raise ConfigError("docx must be an object")
    enabled = value.get("enabled")
    if not isinstance(enabled, bool):
        raise ConfigError("docx.enabled must be true or false")
    return DocxSettings(enabled=enabled)


def _html(value: Any) -> HtmlSettings:
    if not isinstance(value, dict):
        raise ConfigError("html must be an object")
    enabled = value.get("enabled")
    if not isinstance(enabled, bool):
        raise ConfigError("html.enabled must be true or false")
    return HtmlSettings(enabled=enabled)


def _pdf(value: Any, base: Path) -> PdfSettings:
    if not isinstance(value, dict):
        raise ConfigError("pdf must be an object")
    enabled = value.get("enabled")
    if not isinstance(enabled, bool):
        raise ConfigError("pdf.enabled must be true or false")
    fonts_dir = value.get("fonts_dir")
    if fonts_dir is not None and (not isinstance(fonts_dir, str) or not fonts_dir.strip()):
        raise ConfigError("pdf.fonts_dir must be a folder path or null")
    return PdfSettings(enabled=enabled, fonts_dir=_path(fonts_dir, base) if fonts_dir is not None else None)


def _llm(value: Any) -> LlmSettings:
    if not isinstance(value, dict):
        raise ConfigError("llm must be an object")
    enabled = value.get("enabled")
    if not isinstance(enabled, bool):
        raise ConfigError("llm.enabled must be true or false")
    provider = value.get("provider")
    if provider not in LLM_PROVIDERS:
        raise ConfigError(f"llm.provider must be one of: {', '.join(LLM_PROVIDERS)}")
    host, model = value.get("host"), value.get("model")
    if not isinstance(host, str) or not host:
        raise ConfigError("llm.host must be a URL")
    if not isinstance(model, str) or not model:
        raise ConfigError("llm.model must be a model name")
    timeout = value.get("timeout_seconds")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ConfigError("llm.timeout_seconds must be a number above 0")
    only_on_conflict = value.get("only_on_conflict")
    if not isinstance(only_on_conflict, bool):
        raise ConfigError("llm.only_on_conflict must be true or false")
    return LlmSettings(enabled=enabled, provider=provider, host=host, model=model, timeout_seconds=float(timeout),
                       only_on_conflict=only_on_conflict)
