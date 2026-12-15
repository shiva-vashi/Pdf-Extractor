# Environment and running

> [Docs](../INDEX.md) › Guides › Environment · Last updated: 2026-12-11

The app always runs in the project's own virtual environment, `.venv`, so its packages never clash with other
Python projects on the machine. [uv](https://docs.astral.sh/uv/) builds and updates that environment from
`pyproject.toml` and `uv.lock`, so there is no one-time manual setup to repeat. Install uv once per machine:

```powershell
winget install astral-sh.uv
```

On Linux and macOS, see the [uv install guide](https://docs.astral.sh/uv/getting-started/installation/). uv also
downloads Python 3.14 itself when the machine has no suitable one (`.python-version` names the version).

## Run the app

```powershell
.\run.ps1 [PATH ...] [main.py options]   # no PATH: the PDFs in input_dir
```

On Linux and macOS use the shell script, which behaves the same:

```sh
./run.sh [PATH ...] [main.py options]
```

`run.ps1` also works in PowerShell 7 on Linux and macOS.

From cmd, a `.bat` file or Task Scheduler, use `run.bat` with the same arguments. It starts `run.ps1` with pwsh
when installed, else Windows PowerShell.

Each run:

1. Calls `uv run --no-dev main.py`, which creates `.venv` if it is missing and installs or updates the runtime
   packages to the versions in `uv.lock` when they differ. When nothing changed this takes a moment and installs
   nothing.
2. Runs `main.py` in `.venv`, passing every argument through.
3. Exits with `main.py`'s exit code ([CLI exit codes](../reference/cli.md#exit-codes)), or 1 if uv is missing.

## Set up or repair the environment

```powershell
uv sync              # runtime packages plus the dev group: pytest, ruff, mypy
uv sync --no-dev     # runtime packages only
uv sync --reinstall  # reinstall every package
```

To start over, delete `.venv` and run `uv sync` again. `.venv` is gitignored.

## Windows on ARM

PyMuPDF and tesserocr publish no Windows ARM64 builds (for any Python version), so an ARM64 Python can't install
them. On an ARM64 Windows machine, `run.ps1` therefore asks uv for an **x64** Python 3.14
(`cpython-3.14-windows-x86_64-none`), which Windows 11 runs under its built-in x64 emulation. uv downloads it if
needed and rebuilds an existing ARM64 `.venv` with it. Everything, including OCR, works there; nothing else
changes.

To set up the environment by hand on such a machine, pass the same interpreter to uv:

```powershell
uv sync --python cpython-3.14-windows-x86_64-none
```

If a run fails with "Access is denied" or "being used by another process" while `.venv` is rebuilt, a virus scan
or VS Code is reading the new files: run it again.

Other ARM machines need nothing special: Linux ARM64 (aarch64) gets native builds of every package. On macOS
with Apple Silicon, uv builds tesserocr from source, which needs Tesseract first: `brew install tesseract`.

## Run checks in the environment

```powershell
uv run ruff check .
uv run python -m mypy
uv run pytest tests
```

`uv run` syncs `.venv` first, dev group included, so no separate setup step is needed.

## Run tests in VS Code

Open the project folder in VS Code and accept the recommended extensions (Python, Python Debugger, Ruff).
`.vscode/settings.json` points VS Code at `.venv` and turns on pytest, so the **Testing** panel (beaker icon)
lists every test, runs them, and reruns discovery on save. Run `uv sync` once first so pytest is in `.venv`.

`.vscode/launch.json` adds two debug configurations: **Debug current test file** (open a test file, press F5) and
**Run main.py** (runs the app on `input_dir` with debug output).

`.vscode/tasks.json` adds tasks (**Terminal > Run Task**): **Set up environment** (`uv sync`), **Run extractor**,
**Run extractor on a PDF or folder**, **Test**, **Test with coverage**, **Lint (ruff)**, **Type check (mypy)** and
**Check all** (all three checks, as CI runs them; `Ctrl+Shift+B`).

## Dependencies and pinned versions

`pyproject.toml` lists the runtime packages under `[project] dependencies` and the development tools under
`[dependency-groups] dev`, with minimum versions. `uv.lock` pins the exact version of every package they pull in,
for every platform, so every install (yours, CI, another machine) gets the same versions. Commit it.

```powershell
uv add "pypdf>=7.4"          # add or raise a runtime dependency (updates pyproject.toml and uv.lock)
uv add --dev "pytest>=9.3"   # the same for a dev tool
uv remove pypdf              # drop one
uv lock --upgrade            # move every package to its newest allowed version
uv lock --upgrade-package pymupdf
```

After editing `pyproject.toml` by hand, run `uv lock`. CI installs with `--locked`, so it fails when `uv.lock` is
out of date. Dependabot proposes lock updates weekly.
