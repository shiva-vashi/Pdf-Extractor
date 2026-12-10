"""python -m pdf_extractor [PATH ...]: the same as python main.py."""

import sys

from pdf_extractor.main import main

sys.exit(main())
