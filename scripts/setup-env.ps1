<#
.SYNOPSIS
    Creates or updates the project's virtual environment (.venv). Safe to run any number of times.

.DESCRIPTION
    - Creates .venv with Python 3.11+ if it is missing or broken.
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
$venvPython = Join-Path $venv "Scripts\python.exe"
$stamp = Join-Path $venv ".requirements.sha256"

function Find-BasePython {
    if ($Python) { return $Python }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*\WindowsApps\*") { return $cmd.Source }
    if (Get-Command py -ErrorAction SilentlyContinue) { return (& py -3 -c "import sys; print(sys.executable)").Trim() }
    throw "Python 3.11+ not found; pass -Python C:\path\to\python.exe"
}

if ($Recreate -and (Test-Path $venv)) {
    Write-Host "Removing $venv"
    Remove-Item -Recurse -Force $venv
}

$healthy = (Test-Path $venvPython) -and ((& $venvPython -c "import sys; print(sys.version_info >= (3, 11))" 2>$null) -eq "True")
if (-not $healthy) {
    if (Test-Path $venv) { Remove-Item -Recurse -Force $venv }
    $base = Find-BasePython
    $ok = (& $base -c "import sys; print(sys.version_info >= (3, 11))").Trim()
    if ($ok -ne "True") { throw "$base is older than Python 3.11" }
    Write-Host "Creating .venv with $base"
    & $base -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed" }
}

$files = @(Join-Path $root "requirements.txt")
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
foreach ($f in $files) { $pipArgs += @("-r", $f) }
Write-Host "Installing: $($files | ForEach-Object { Split-Path -Leaf $_ })"
& $venvPython @pipArgs
if ($LASTEXITCODE -ne 0) { throw "pip install failed; .venv left as is, run again to retry" }

Set-Content -Path $stamp -Value $hash -NoNewline
Write-Host ".venv ready: $venvPython"
