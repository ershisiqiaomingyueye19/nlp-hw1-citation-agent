@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"

rem Default entry is the launcher (the input form): nothing is crawled and no
rem previous scholar is assumed until the form is submitted.
rem Pass --run DIR / --list / --file to go straight to a specific dashboard.
set "ARGS=%*"
if "%~1"=="" set "ARGS=--new"

rem Prefer Python Launcher (py -3); fall back to python on PATH.
where py >nul 2>nul
if %errorlevel%==0 goto :runpy
where python >nul 2>nul
if %errorlevel%==0 goto :runpython
echo Python 3.10+ not found. Please install Python and add it to PATH.
pause
exit /b 1

:runpy
py -3 "%~dp0scripts\open_dashboard.py" %ARGS%
goto :done

:runpython
python "%~dp0scripts\open_dashboard.py" %ARGS%
goto :done

:done
if errorlevel 1 pause
endlocal
