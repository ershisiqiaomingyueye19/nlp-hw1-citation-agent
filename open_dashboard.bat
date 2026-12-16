@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"

rem Prefer Python Launcher (py -3); fall back to python on PATH.
where py >nul 2>nul
if %errorlevel%==0 goto :runpy
where python >nul 2>nul
if %errorlevel%==0 goto :runpython
echo Python 3.10+ not found. Please install Python and add it to PATH.
pause
exit /b 1

:runpy
py -3 "%~dp0scripts\open_dashboard.py" %*
goto :done

:runpython
python "%~dp0scripts\open_dashboard.py" %*
goto :done

:done
if errorlevel 1 pause
endlocal
