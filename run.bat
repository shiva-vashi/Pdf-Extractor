@echo off
rem Runs the PDF extractor with uv (run.ps1), which creates or updates the project's .venv first. Arguments go to
rem main.py, for example: run.bat books\gita.pdf -v
set "PS=powershell"
where pwsh >nul 2>nul && set "PS=pwsh"
%PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
exit /b %errorlevel%
