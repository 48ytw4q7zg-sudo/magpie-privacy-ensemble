@echo off
setlocal
rem Launcher for Magpie privacyModels: runs bridge.py with the plugin's own venv,
rem or falls back to a system Python 3.13 when the venv has not been created yet.
rem Magpie appends the selected model directory, so all arguments are forwarded.
set "PLUGIN_DIR=%~dp0.."
if exist "%PLUGIN_DIR%\.venv\Scripts\python.exe" (
  "%PLUGIN_DIR%\.venv\Scripts\python.exe" "%PLUGIN_DIR%\bridge.py" %*
  exit /b %ERRORLEVEL%
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3.13 "%PLUGIN_DIR%\bridge.py" %*
) else (
  python "%PLUGIN_DIR%\bridge.py" %*
)
exit /b %ERRORLEVEL%