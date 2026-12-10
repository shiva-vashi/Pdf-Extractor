"""One book through the extractors, scoring, the optional LLM and OCR, into page files and a manifest."""

from pdf_extractor.pipeline.book import process_book
from pdf_extractor.pipeline.decision import FLAG_DISAGREE, FLAG_NO_TEXT, FLAG_OCR, FLAG_OCR_DEFERRED, FLAG_OCR_EMPTY
from pdf_extractor.pipeline.summary import BookSummary

__all__ = ["FLAG_DISAGREE", "FLAG_NO_TEXT", "FLAG_OCR", "FLAG_OCR_DEFERRED", "FLAG_OCR_EMPTY", "BookSummary",
           "process_book"]
