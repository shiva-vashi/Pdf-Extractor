from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}


def safe_name(name: str) -> str:
    """`name` with the characters Windows doesn't allow in file names replaced by underscores."""
    name = _INVALID_NAME_CHARS.sub("_", name).strip(" .")
    if name.split(".")[0].upper() in _RESERVED_NAMES:
        name += "_"
    return name or "untitled"


def read_json(path: str | Path, default: Any = None) -> Any:
    """The parsed JSON at `path`, or `default` when the file doesn't exist."""
    path = Path(path)
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path: str | Path, data: Any) -> None:
    """Write `data` as UTF-8 JSON through a temporary file, so a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def write_text(path: str | Path, text: str) -> None:
    """Write `text` as UTF-8 with \\n line ends through a temporary file, so a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
