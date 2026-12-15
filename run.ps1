<#
.SYNOPSIS
    Runs the PDF extractor with uv, which creates or updates the project's .venv first when needed (exact versions
    from uv.lock). All arguments are passed to main.py. Needs uv: https://docs.astral.sh/uv/

.EXAMPLE
    .\run.ps1 books\gita.pdf
    .\run.ps1 books\ --llm -v
#>
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "uv not found. Install it with: winget install astral-sh.uv  (or see https://docs.astral.sh/uv/)"
    exit 1
}
# Windows PowerShell 5.1 has no $IsWindows and only runs on Windows.
$onWindows = ($PSVersionTable.PSEdition -eq "Desktop") -or $IsWindows
# PyMuPDF and tesserocr publish no Windows ARM64 wheels, so on Windows on ARM the venv uses x64 Python, which
# Windows 11 runs under emulation (uv downloads it if needed). The registry gives the OS architecture even from an
# emulated x64 shell.
$envKey = "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
$uvArgs = @("run", "--no-dev", "--project", $root)
if ($onWindows -and ((Get-ItemProperty $envKey -ErrorAction SilentlyContinue).PROCESSOR_ARCHITECTURE -eq "ARM64")) {
    $uvArgs += @("--python", "cpython-3.14-windows-x86_64-none")
}
& uv @uvArgs (Join-Path $root "main.py") @args
exit $LASTEXITCODE
