"""Command line for the PDF text extractor. The code is in src/pdf_extractor; this file only launches it.

Usage:
    python main.py                               # every *.pdf in input_dir (config.local.json / config.json)
    python main.py book.pdf                      # one book, output in config.json's output_dir
    python main.py "D:\\Books" --out D:\\Out      # every *.pdf in a folder (not recursive)
    python main.py book.pdf --book-id gita-bhashya
    python main.py book.pdf --llm                # enable the LLM chooser for this run (Ollama)
    python main.py book.pdf --no-llm             # disable it, even when config.json enables it
    python main.py book.pdf --combine            # also write <book>/combined.txt at the end of the book
    python main.py --combine-only                # only rebuild combined.txt from existing page files (no OCR)
    python main.py book.pdf --docx               # also write <book>/<book>.docx, editable, from combined.txt
    python main.py --docx-only                   # only rebuild the .docx from the existing combined.txt
    python main.py book.pdf --pdf                # also write <book>/<book>.pdf, set like the .docx, from combined.txt
    python main.py book.pdf --html               # also write <book>/<book>.html; print it from a browser to make a PDF
    python main.py --html-only                   # only rebuild the .html from the existing combined.txt
    python main.py --pdf-only                    # only rebuild the .pdf from the existing combined.txt
    python main.py --help                        # Show this help message and exit

Exit code: 0 every page of every book was written, 1 something failed (a book or a page), 2 bad usage or config.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from pdf_extractor.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
