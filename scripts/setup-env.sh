#!/bin/sh
# Creates or updates the project's .venv on Linux and macOS. Safe to run any number of times.
# Same behavior as scripts/setup-env.ps1: packages are reinstalled only when the requirement files change.
#
#   scripts/setup-env.sh              runtime packages
#   scripts/setup-env.sh --dev        plus pytest, ruff, mypy
#   scripts/setup-env.sh --force      reinstall even when nothing changed
#   scripts/setup-env.sh --recreate   delete .venv and build it again
#   scripts/setup-env.sh --python /usr/bin/python3.14
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"  # requirement files are named relative to the root, so a path with spaces can't split them
venv="$root/.venv"
venv_python="$venv/bin/python"
stamp="$venv/.requirements.sha256"
dev=0; force=0; recreate=0; base=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dev) dev=1 ;;
        --force) force=1 ;;
        --recreate) recreate=1 ;;
        --python) shift; base="$1" ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

is_supported() { "$1" -c "import sys; sys.exit(0 if sys.version_info >= (3, 14) else 1)" 2>/dev/null; }

if [ "$recreate" = 1 ] && [ -d "$venv" ]; then echo "Removing $venv"; rm -rf "$venv"; fi
if ! [ -x "$venv_python" ] || ! is_supported "$venv_python"; then
    rm -rf "$venv"
    if [ -z "$base" ]; then base=$(command -v python3 || command -v python || true); fi
    [ -n "$base" ] || { echo "Python 3.14+ not found; pass --python /path/to/python3" >&2; exit 1; }
    is_supported "$base" || { echo "$base is older than Python 3.14" >&2; exit 1; }
    echo "Creating .venv with $base"
    "$base" -m venv "$venv"
fi

# constraints.txt pins exact versions (requirements.txt includes it with -c), so it is part of the hash.
files="requirements.txt constraints.txt"
[ "$dev" = 1 ] && files="$files requirements-dev.txt"
if command -v sha256sum >/dev/null 2>&1; then sum="sha256sum"; else sum="shasum -a 256"; fi
hash=""
for f in $files; do hash="$hash${hash:+;}$($sum "$f" | cut -d' ' -f1)"; done
[ "$dev" = 1 ] && hash="$hash;dev"
current=$(cat "$stamp" 2>/dev/null || true)
# A dev install also satisfies a runtime-only request (its stamp starts with the runtime hashes).
case "$current" in "$hash"|"$hash;"*";dev") up_to_date=1 ;; *) up_to_date=0 ;; esac
if [ "$force" = 0 ] && [ "$up_to_date" = 1 ]; then echo ".venv is up to date"; exit 0; fi

"$venv_python" -m pip install --upgrade pip --quiet
set --
for f in $files; do case "$f" in *constraints.txt) ;; *) set -- "$@" -r "$f" ;; esac; done
echo "Installing: $*"
"$venv_python" -m pip install --quiet "$@" || { echo "pip install failed; .venv left as is, run again to retry" >&2; exit 1; }
printf '%s' "$hash" > "$stamp"
echo ".venv ready: $venv_python"
