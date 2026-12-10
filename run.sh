#!/bin/sh
# Runs the PDF extractor in the project's .venv on Linux and macOS, creating or updating it first. Arguments go to
# main.py, for example: ./run.sh books/gita.pdf -v   (run.ps1 / run.bat are the Windows equivalents)
set -e
root=$(cd "$(dirname "$0")" && pwd)
"$root/scripts/setup-env.sh"
exec "$root/.venv/bin/python" "$root/main.py" "$@"
