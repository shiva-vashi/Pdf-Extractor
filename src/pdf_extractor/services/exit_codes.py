"""The process exit codes (docs/reference/cli.md)."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0      # every page of every book was written
    FAILED = 1  # something failed (a book or a page); the rest still ran
    USAGE = 2   # bad usage or config; nothing was processed
