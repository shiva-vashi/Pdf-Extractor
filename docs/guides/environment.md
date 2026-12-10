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
| `.venv` missing, or its Python is broken or older than 3.11 | Builds a new `.venv` from `python`, else `py -3` (Linux, macOS: `python3`, else `python`) |
| Requirement files unchanged since the last install | Nothing: prints `.venv is up to date` |
| `requirements.txt`, `constraints.txt` (or, with `-Dev`, `requirements-dev.txt`) changed | Runs `pip install -r` for them |
| A dev install already done, runtime requested | Nothing: the dev install covers it |
| pip fails | Stops with an error and leaves the hash unchanged, so the next run retries |

The record of the last good install is `.venv\.requirements.sha256`: a SHA-256 of each requirement file. `.venv`
is gitignored.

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
