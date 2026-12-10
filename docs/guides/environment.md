# Environment and running

> [Docs](../INDEX.md) › Guides › Environment · Last updated: 2026-12-10

The app always runs in the project's own virtual environment, `.venv`, so its packages never clash with other
Python projects on the machine. The scripts keep that environment current on every run; there is no one-time
manual setup to repeat.

## Run the app

```powershell
.\run.ps1 [PATH ...] [main.py options]   # no PATH: the PDFs in input_dir
```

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
| `.venv` missing, or its Python is broken or older than 3.11 | Builds a new `.venv` from `python`, else `py -3` |
| Requirement files unchanged since the last install | Nothing: prints `.venv is up to date` |
| `requirements.txt` (or, with `-Dev`, `requirements-dev.txt`) changed | Runs `pip install -r` for them |
| A dev install already done, runtime requested | Nothing: the dev install covers it |
| pip fails | Stops with an error and leaves the hash unchanged, so the next run retries |

The record of the last good install is `.venv\.requirements.sha256`: a SHA-256 of each requirement file. `.venv`
is gitignored.

## Run checks in the environment

```powershell
.\scripts\setup-env.ps1 -Dev
.\.venv\Scripts\python -m unittest discover -s tests
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m mypy .
```
