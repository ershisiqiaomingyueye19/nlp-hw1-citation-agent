@echo off
rem One-click entry: open the launcher first. Nothing is crawled until the user
rem fills in the scholar and range and presses "开始分析" in the browser.
rem Needs .env with LLM key + contacts; see docs\api_setup.md
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=src

set "PYTHON=py -3"
py -3 -c "import sys" >nul 2>&1
if errorlevel 1 set "PYTHON=python"

echo Opening launcher (no crawling yet) ...
%PYTHON% -m citation_agent.dashboard_view --new
if errorlevel 1 (
  echo.
  echo Failed to open the launcher. Check the message above.
  pause
  exit /b 1
)
exit /b 0