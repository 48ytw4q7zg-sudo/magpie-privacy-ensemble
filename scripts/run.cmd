@echo off
setlocal
rem Magpie appends the selected model directory as the final argument.
rem Python and model weights are managed in the user's local application data.
set "INSTALL_ROOT=%LOCALAPPDATA%\Magpie\PrivacyEnsemble"
if "%LOCALAPPDATA%"=="" set "INSTALL_ROOT=%USERPROFILE%\AppData\Local\Magpie\PrivacyEnsemble"
set "VENV_PY=%INSTALL_ROOT%\venv\Scripts\python.exe"
set "PLUGIN_DIR=%~dp0.."

if not exist "%VENV_PY%" (
  echo ERROR: Automatic setup is incomplete. Open the Magpie Privacy Ensemble plugin page and retry installation. 1>&2
  exit /b 9009
)
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)" >nul 2>nul
if errorlevel 1 (
  echo ERROR: Managed Python 3.13 is missing or damaged. Reopen the plugin page and retry installation. 1>&2
  exit /b 9009
)

"%VENV_PY%" "%PLUGIN_DIR%\bridge.py" %*
exit /b %ERRORLEVEL%
