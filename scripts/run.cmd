@echo off
setlocal
rem Magpie appends the selected model directory; preserve all arguments.
set "PLUGIN_DIR=%~dp0.."
set "VENV_PY=%PLUGIN_DIR%\.venv\Scripts\python.exe"

if exist "%VENV_PY%" (
  "%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)" >nul 2>nul
  if not errorlevel 1 goto run_venv
)

where py >nul 2>nul
if not errorlevel 1 (
  py -3.13 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)" >nul 2>nul
  if not errorlevel 1 goto run_py
)

where python >nul 2>nul
if not errorlevel 1 (
  python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)" >nul 2>nul
  if not errorlevel 1 goto run_python
)

echo ERROR: Python 3.13 x64 was not found. Run scripts\setup.ps1 -Mode cpu or -Mode cuda126 first. 1>&2
exit /b 9009

:run_venv
"%VENV_PY%" "%PLUGIN_DIR%\bridge.py" %*
exit /b %ERRORLEVEL%

:run_py
py -3.13 "%PLUGIN_DIR%\bridge.py" %*
exit /b %ERRORLEVEL%

:run_python
python "%PLUGIN_DIR%\bridge.py" %*
exit /b %ERRORLEVEL%
