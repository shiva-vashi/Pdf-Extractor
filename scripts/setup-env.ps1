<#
.SYNOPSIS
    Creates or updates the project's virtual environment (.venv). Safe to run any number of times.
    Works in Windows PowerShell 5.1 and in PowerShell 7 on Windows, Linux and macOS (scripts/setup-env.sh is the
    same for sh).

.DESCRIPTION
    - Creates .venv with Python 3.14+ if it is missing or broken. On Windows on ARM it must be x64 Python (run
      under emulation), since PyMuPDF and tesserocr have no ARM64 builds; an ARM64 .venv is rebuilt.
    - Installs requirements.txt (and requirements-dev.txt with -Dev) only when those files changed since the
      last successful install. A hash of them is kept in .venv\.requirements.sha256.
    - -Force reinstalls even when nothing changed. -Recreate deletes .venv and builds it again.

.EXAMPLE
    .\scripts\setup-env.ps1            # runtime packages
    .\scripts\setup-env.ps1 -Dev       # plus pytest, ruff, mypy
    .\scripts\setup-env.ps1 -Recreate  # start over
#>
[CmdletBinding()]
param(
    [switch]$Dev,
    [switch]$Force,
    [switch]$Recreate,
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root ".venv"
# Windows PowerShell 5.1 has no $IsWindows and only runs on Windows.
$onWindows = ($PSVersionTable.PSEdition -eq "Desktop") -or $IsWindows
$venvPython = if ($onWindows) { Join-Path $venv "Scripts\python.exe" } else { Join-Path $venv "bin/python" }
$stamp = Join-Path $venv ".requirements.sha256"

# PyMuPDF and tesserocr publish no Windows ARM64 wheels, so on Windows on ARM the venv uses x64 Python, which
# Windows 11 runs under emulation. The registry gives the OS architecture even from an emulated x64 shell.
$envKey = "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
$needX64 = $onWindows -and ((Get-ItemProperty $envKey -ErrorAction SilentlyContinue).PROCESSOR_ARCHITECTURE -eq "ARM64")
$check = "import sys; print(sys.version_info >= (3, 14))"
if ($needX64) { $check = "import sys, sysconfig; print(sys.version_info >= (3, 14) and sysconfig.get_platform() == 'win-amd64')" }
$requirement = if ($needX64) {
    "Windows on ARM needs x64 Python 3.14+ (PyMuPDF and tesserocr have no ARM64 builds): install python-3.x.y-amd64.exe from python.org, or pass -Python C:\path\to\x64\python.exe"
} else { "Python 3.14+ is required; pass -Python C:\path\to\python.exe" }

function Test-Python([string]$exe) {
    return (Test-Path $exe) -and ((& $exe -c $check 2>$null) -eq "True")
}

function Find-BasePython {
    if ($Python) { return $Python }
    if (-not $onWindows) {
        foreach ($name in "python3", "python") {
            $cmd = Get-Command $name -ErrorAction SilentlyContinue
            if ($cmd) { return $cmd.Source }
        }
        throw "Python 3.14+ not found; pass -Python /path/to/python3"
    }
    $candidates = @()
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*\WindowsApps\*") { $candidates += $cmd.Source }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        # Every interpreter the launcher knows, newest first, so ARM64 machines can find an x64 one.
        $candidates += & py -0p 2>$null | ForEach-Object { if ($_ -match "([A-Za-z]:\\.*python\.exe)\s*$") { $Matches[1] } }
    }
    foreach ($candidate in $candidates) { if (Test-Python $candidate) { return $candidate } }
    throw "No suitable Python found. $requirement"
}

if ($Recreate -and (Test-Path $venv)) {
    Write-Host "Removing $venv"
    Remove-Item -Recurse -Force $venv
}

if (-not (Test-Python $venvPython)) {
    if (Test-Path $venv) { Remove-Item -Recurse -Force $venv }
    $base = Find-BasePython
    if (-not (Test-Python $base)) { throw "$base is not suitable. $requirement" }
    Write-Host "Creating .venv with $base"
    & $base -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed" }
}

# constraints.txt pins exact versions (requirements.txt includes it with -c), so it is part of the hash.
$files = @((Join-Path $root "requirements.txt"), (Join-Path $root "constraints.txt"))
if ($Dev) { $files += Join-Path $root "requirements-dev.txt" }
# .NET hashing rather than Get-FileHash, whose module may not load when Windows PowerShell is started from pwsh.
$sha = [System.Security.Cryptography.SHA256]::Create()
$hash = ($files | ForEach-Object { [System.BitConverter]::ToString($sha.ComputeHash([System.IO.File]::ReadAllBytes($_))) -replace "-", "" }) -join ";"
$sha.Dispose()
if ($Dev) { $hash += ";dev" }
$current = if (Test-Path $stamp) { (Get-Content $stamp -Raw).Trim() } else { "" }

# A dev install also satisfies a runtime-only request.
$satisfied = ($current -eq $hash) -or ((-not $Dev) -and $current.StartsWith($hash + ";") -and $current.EndsWith(";dev"))
if ($satisfied -and -not $Force) {
    Write-Host ".venv is up to date"
    exit 0
}

& $venvPython -m pip install --upgrade pip --quiet
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
$pipArgs = @("-m", "pip", "install", "--quiet")
foreach ($f in $files) { if ((Split-Path -Leaf $f) -ne "constraints.txt") { $pipArgs += @("-r", $f) } }
Write-Host "Installing: $($files | ForEach-Object { Split-Path -Leaf $_ })"
& $venvPython @pipArgs
if ($LASTEXITCODE -ne 0) { throw "pip install failed; .venv left as is, run again to retry" }

Set-Content -Path $stamp -Value $hash -NoNewline
Write-Host ".venv ready: $venvPython"
