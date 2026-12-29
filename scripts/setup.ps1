[CmdletBinding()]
param(
    [ValidateSet("cuda126", "cpu")]
    [string]$Mode = "cuda126"
)

$ErrorActionPreference = "Stop"
$PluginRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPath = Join-Path $PluginRoot ".venv"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"

$PythonKind = $null
$PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($PythonLauncher) {
    & py -3.13 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) {
        $PythonKind = "py"
    }
}

if (-not $PythonKind) {
    $SystemPython = Get-Command python -ErrorAction SilentlyContinue
    if ($SystemPython) {
        & python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) {
            $PythonKind = "python"
        }
    }
}

if (-not $PythonKind) {
    throw "Python 3.13 x64 was not found. Install it and make it available as py -3.13 or python."
}

if (-not (Test-Path $VenvPython)) {
    if ($PythonKind -eq "py") {
        & py -3.13 -m venv $VenvPath
    } else {
        & python -m venv $VenvPath
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to create the virtual environment." }
}
& $VenvPython -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "The existing .venv does not use Python 3.13. Remove .venv and rerun this script."
}

& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Failed to upgrade pip." }

$Requirements = if ($Mode -eq "cpu") {
    Join-Path $PluginRoot "requirements-cpu.txt"
} else {
    Join-Path $PluginRoot "requirements.txt"
}

& $VenvPython -m pip install -r $Requirements
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed. Check the Python version and package index connectivity."
}

Write-Host ""
Write-Host "Python environment is ready:"
Write-Host "  Mode: $Mode"
Write-Host "  Interpreter: $VenvPython"
Write-Host "  Next: run scripts\doctor.py --weights-root <absolute-model-folder>"
Write-Host "Model weights and pf-serve binaries must be downloaded separately."
