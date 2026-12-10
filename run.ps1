<#
.SYNOPSIS
    Runs the PDF extractor inside the project's .venv, creating or updating it first when needed.
    All arguments are passed to main.py.

.EXAMPLE
    .\run.ps1 books\gita.pdf
    .\run.ps1 books\ --llm -v
#>
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
& (Join-Path (Join-Path $root "scripts") "setup-env.ps1")
if (-not $?) { exit 1 }
$onWindows = ($PSVersionTable.PSEdition -eq "Desktop") -or $IsWindows
$python = if ($onWindows) { Join-Path $root ".venv\Scripts\python.exe" } else { Join-Path $root ".venv/bin/python" }
& $python (Join-Path $root "main.py") @args
exit $LASTEXITCODE
