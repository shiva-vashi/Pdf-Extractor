@echo off
rem Runs the PDF extractor in the project's .venv, creating or updating it first. Arguments go to main.py,
rem for example: run.bat books\gita.pdf -v
set "PS=powershell"
where pwsh >nul 2>nul && set "PS=pwsh"
%PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
exit /b %errorlevel%
