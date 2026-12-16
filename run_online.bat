@echo off
rem One-click online run: crawl the live APIs, then open the dashboard.
rem Needs .env with LLM key + contacts; see docs\api_setup.md
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=src

set "PYTHON=py -3"
py -3 -c "import sys" >nul 2>&1
if errorlevel 1 set "PYTHON=python"

echo [1/2] running online corpus (this takes minutes) ...
%PYTHON% -m citation_agent.cli run --config configs\chenlu.yaml --corpus online --out outputs\live_show
if errorlevel 1 (
  echo.
  echo Run failed. Check outputs\live_show and outputs\_logs for details.
  pause
  exit /b 1
)

echo [2/2] opening dashboard ...
%PYTHON% -m citation_agent.dashboard_view --run outputs\live_show
exit /b 0