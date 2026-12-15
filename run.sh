#!/bin/sh
# Runs the PDF extractor with uv on Linux and macOS; uv creates or updates the project's .venv first (exact
# versions from uv.lock). Arguments go to main.py, for example: ./run.sh books/gita.pdf -v
# (run.ps1 / run.bat are the Windows equivalents). Needs uv: https://docs.astral.sh/uv/
set -e
root=$(cd "$(dirname "$0")" && pwd)
command -v uv >/dev/null 2>&1 || { echo "uv not found; see https://docs.astral.sh/uv/ to install it" >&2; exit 1; }
exec uv run --no-dev --project "$root" "$root/main.py" "$@"
