# Environment and running

> [Docs](../INDEX.md) › Guides › Environment · Last updated: 2026-12-10

The app always runs in the project's own virtual environment, `.venv`, so its packages never clash with other
Python projects on the machine. The scripts keep that environment current on every run; there is no one-time
manual setup to repeat.

## Run the app

```powershell
.\run.ps1 [PATH ...] [main.py options]   # no PATH: the PDFs in input_dir
```

On Linux and macOS use the shell scripts, which behave the same:

```sh
./run.sh [PATH ...] [main.py options]
scripts/setup-env.sh [--dev] [--force] [--recreate] [--python /usr/bin/python3]
```

`run.ps1` and `setup-env.ps1` also work in PowerShell 7 on Linux and macOS (`.venv/bin/python` there).

From cmd, a `.bat` file or Task Scheduler, use `run.bat` with the same arguments. It starts `run.ps1` with pwsh
when installed, else Windows PowerShell.

Each run:

1. Calls `scripts\setup-env.ps1`, which creates or updates `.venv` when needed (see below).
2. Runs `main.py` with `.venv\Scripts\python.exe`, passing every argument through.
3. Exits with `main.py`'s exit code ([CLI exit codes](../reference/cli.md#exit-codes)), or 1 if setup failed.

## Set up or repair the environment

```powershell
.\scripts\setup-env.ps1             # runtime packages (requirements.txt)
.\scripts\setup-env.ps1 -Dev        # plus requirements-dev.txt: pytest, ruff, mypy
.\scripts\setup-env.ps1 -Force      # reinstall even if nothing changed
.\scripts\setup-env.ps1 -Recreate   # delete .venv and build it again
.\scripts\setup-env.ps1 -Python C:\Python314\python.exe   # pick the base interpreter
```

| Situation | What setup-env does |
|---|---|
| `.venv` missing, or its Python is broken or older than 3.14 | Builds a new `.venv` from `python`, else the newest Python `py -0p` lists (Linux, macOS: `python3`, else `python`) |
| Windows on ARM and `.venv` is not x64 | Rebuilds it with an x64 Python ([Windows on ARM](#windows-on-arm)) |
| Requirement files unchanged since the last install | Nothing: prints `.venv is up to date` |
| `requirements.txt`, `constraints.txt` (or, with `-Dev`, `requirements-dev.txt`) changed | Runs `pip install -r` for them |
| A dev install already done, runtime requested | Nothing: the dev install covers it |
| pip fails | Stops with an error and leaves the hash unchanged, so the next run retries |

The record of the last good install is `.venv\.requirements.sha256`: a SHA-256 of each requirement file. `.venv`
is gitignored.

## Windows on ARM

PyMuPDF and tesserocr publish no Windows ARM64 builds (for any Python version), so an ARM64 Python can't install
them. On an ARM64 Windows machine, `setup-env.ps1` therefore builds `.venv` from an **x64** Python 3.14+, which
Windows 11 runs under its built-in x64 emulation. Everything, including OCR, works there; nothing else changes.

- It looks at `python` on PATH, then every interpreter `py -0p` lists, and uses the first x64 one.
- An existing ARM64 `.venv` is deleted and rebuilt with x64 Python on the next run.
- With no x64 Python installed it stops and says so. Install one per user, next to any ARM64 Python, from the
  python.org **Windows installer (64-bit)**, `python-3.x.y-amd64.exe` (`winget` may refuse when an ARM64 build of
  the same version is installed). Or pass it explicitly:

```powershell
.\scripts\setup-env.ps1 -Python "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe"
```

If a run fails with "Access is denied" or "being used by another process" while `.venv` is rebuilt, a virus scan
or VS Code is reading the new files: run it again.

Other ARM machines need nothing special: Linux ARM64 (aarch64) gets native builds of every package. On macOS
with Apple Silicon, pip builds tesserocr from source, which needs Tesseract first: `brew install tesseract`.

## Run checks in the environment

```powershell
.\scripts\setup-env.ps1 -Dev
.\.venv\Scripts\python -m pytest tests
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m mypy
```

## Run tests in VS Code

Open the project folder in VS Code and accept the recommended extensions (Python, Python Debugger, Ruff).
`.vscode/settings.json` points VS Code at `.venv` and turns on pytest, so the **Testing** panel (beaker icon)
lists every test, runs them, and reruns discovery on save. Run `.\scripts\setup-env.ps1 -Dev` once first so
pytest is in `.venv`.

`.vscode/launch.json` adds two debug configurations: **Debug current test file** (open a test file, press F5) and
**Run main.py** (runs the app on `input_dir` with debug output).

`.vscode/tasks.json` adds tasks (**Terminal > Run Task**): **Set up environment**, **Run extractor**, **Run
extractor on a PDF or folder**, **Test**, **Test with coverage**, **Lint (ruff)**, **Type check (mypy)** and
**Check all** (all three checks, as CI runs them; `Ctrl+Shift+B`).

## Pinned versions

`requirements.txt` and `requirements-dev.txt` hold minimum versions. `constraints.txt` pins the exact version of
every package they pull in, and both files include it with `-c`, so every install (yours, CI, another machine)
gets the same versions. After changing a requirement or upgrading packages in `.venv`, regenerate it:

```powershell
.\.venv\Scripts\python scripts\freeze_constraints.py
```
