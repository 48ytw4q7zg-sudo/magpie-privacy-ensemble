[CmdletBinding()]
param(
    [string]$InstallRoot = "",
    [ValidateSet("daily", "safe", "balanced", "strict")]
    [string]$Profile = "strict",
    [ValidateSet("auto", "cpu", "cuda126")]
    [string]$Accelerator = "auto"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

# Windows PowerShell 5.1 may otherwise negotiate an obsolete TLS default
# when curl.exe is unavailable and Invoke-WebRequest is used as the fallback.
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$PluginRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PackageManifestPath = Join-Path $PluginRoot "package.json"
$PackageManifest = Get-Content -LiteralPath $PackageManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$PluginRevision = [string]$PackageManifest.version
if ($PluginRevision -notmatch '^\d+\.\d+\.\d+$') {
    throw "package.json must contain a three-part numeric version."
}
if ([string]::IsNullOrWhiteSpace($InstallRoot)) {
    $Base = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HOME "AppData\Local" }
    $InstallRoot = Join-Path $Base "Magpie\PrivacyEnsemble"
}
$InstallRoot = [System.IO.Path]::GetFullPath($InstallRoot)

$ToolsRoot = Join-Path $InstallRoot "tools"
$DownloadsRoot = Join-Path $InstallRoot "downloads"
$PythonRoot = Join-Path $InstallRoot "python"
$VenvRoot = Join-Path $InstallRoot "venv"
$VenvPython = Join-Path $VenvRoot "Scripts\python.exe"
$ModelsRoot = Join-Path $InstallRoot "models"
$ModelRoot = Join-Path $ModelsRoot $Profile
$UvPath = Join-Path $ToolsRoot "uv.exe"

$UvVersion = "0.14.0"
$UvUrl = "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip"
$UvSize = 15809813
$UvSha = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"

$PfServeUrl = "https://github.com/yetone/magpie/releases/download/pf-v5/pf-serve-windows-amd64.zip"
$PfServeSize = 23633999
$PfServeSha = "ef346232d356107fbe6e612e92d6f09717b7d8c267081c9ec29f2a9d47566e10"

$AstrRevision = "v0.1.3"
$AstrOnnxSha = "0a070d3113615e33ba3b84d6bd486f663a377c04c4b056e7381732179f51832a"
$AstrDataSha = "0ba34216ceead01e0ae2dfd8e46d52b67e7aee80b04f722d9b758613a91c0067"
$AstrTokenizerSha = "0cf3b235ef125658015a6c8026a5fe6f28088bf825101a990ec18a10200feef4"

$GlinerRevision = "bb79244"
$PrivacyRevision = "935d86882f4b5dc6e0eef05aae48ae5ba0a82a7a"
$PrivacyModelSize = 1637572192
$PrivacyModelSha = "80efc1803eda7c095a79741d2008c07e2e0a57b01bac8825fbeb448fd097998c"

function Write-ProgressLine([int]$Percent, [string]$Message) {
    Write-Output ("PROGRESS:{0}:{1}" -f $Percent, $Message)
}

function Ensure-Directory([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        New-Item -ItemType Directory -Path $Path -Force | Out-Null
    }
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-File([string]$Path, [long]$ExpectedSize, [string]$ExpectedSha, [string]$Label) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "$Label is missing: $Path"
    }
    $item = Get-Item -LiteralPath $Path
    if ($item.Length -ne $ExpectedSize) {
        throw "$Label size mismatch: expected $ExpectedSize bytes, received $($item.Length)"
    }
    $actual = Get-Sha256 $Path
    if ($actual -ne $ExpectedSha.ToLowerInvariant()) {
        throw "$Label SHA-256 mismatch. The file was removed; retry the installation."
    }
}

function Download-Verified([string]$Url, [string]$Destination, [long]$ExpectedSize, [string]$ExpectedSha, [string]$Label) {
    Ensure-Directory (Split-Path -Parent $Destination)
    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        try {
            Assert-File $Destination $ExpectedSize $ExpectedSha $Label
            return
        } catch {
            Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
        }
    }

    $Part = "$Destination.part"
    if (Test-Path -LiteralPath $Part -PathType Leaf) {
        $partial = Get-Item -LiteralPath $Part
        if ($partial.Length -gt $ExpectedSize) {
            Remove-Item -LiteralPath $Part -Force
        }
    }

    $Curl = Get-Command "curl.exe" -ErrorAction SilentlyContinue
    if ($Curl) {
        & $Curl.Source "-fL" "--retry" "5" "--retry-delay" "2" "--retry-all-errors" "-C" "-" "-o" $Part $Url
        if ($LASTEXITCODE -ne 0) {
            Remove-Item -LiteralPath $Part -Force -ErrorAction SilentlyContinue
            & $Curl.Source "-fL" "--retry" "5" "--retry-delay" "2" "--retry-all-errors" "-o" $Part $Url
        }
        if ($LASTEXITCODE -ne 0) {
            throw "Download failed for $Label (curl exit $LASTEXITCODE). Check network/proxy and retry."
        }
    } else {
        Invoke-WebRequest -Uri $Url -OutFile $Part -UseBasicParsing
    }

    try {
        Assert-File $Part $ExpectedSize $ExpectedSha $Label
    } catch {
        Remove-Item -LiteralPath $Part -Force -ErrorAction SilentlyContinue
        throw
    }
    Move-Item -LiteralPath $Part -Destination $Destination -Force
}

function Invoke-Native([string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code $LASTEXITCODE - $Executable"
    }
}

function Write-JsonAtomically([string]$Path, [object]$Value, [int]$Depth = 8) {
    $TemporaryPath = "$Path.tmp"
    $Json = ConvertTo-Json -InputObject $Value -Depth $Depth
    $Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    [System.IO.File]::WriteAllText($TemporaryPath, $Json, $Utf8NoBom)
    Move-Item -LiteralPath $TemporaryPath -Destination $Path -Force
}

try {
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw "This automatic installer requires Windows x64."
    }
    if ([Environment]::OSVersion.Version.Major -lt 10) {
        throw "This automatic installer requires Windows 10 or newer."
    }

    $InstallVolume = [System.IO.Path]::GetPathRoot($InstallRoot)
    $InstallDrive = [System.IO.DriveInfo]::new($InstallVolume)
    if ($InstallDrive.AvailableFreeSpace -lt 8GB) {
        $FreeGB = [Math]::Round($InstallDrive.AvailableFreeSpace / 1GB, 1)
        throw "At least 8 GB of free disk space is required. The install drive has only $FreeGB GB available."
    }

    Ensure-Directory $ToolsRoot
    Ensure-Directory $DownloadsRoot
    Ensure-Directory $PythonRoot
    Ensure-Directory $ModelRoot

    Write-ProgressLine 3 "Preparing the private installation directory"
    Write-Output "Install root: $InstallRoot"
    Write-Output "Profile: $Profile"

    # 1. Download and verify a self-contained uv executable. No preinstalled Python is required.
    Write-ProgressLine 6 "Downloading the pinned uv installer"
    $UvArchive = Join-Path $DownloadsRoot "uv-$UvVersion-windows-x64.zip"
    Download-Verified $UvUrl $UvArchive $UvSize $UvSha "uv $UvVersion archive"
    $UvExtract = Join-Path $DownloadsRoot "uv-extract"
    if (Test-Path $UvExtract) { Remove-Item $UvExtract -Recurse -Force }
    Expand-Archive -LiteralPath $UvArchive -DestinationPath $UvExtract -Force
    $UvFound = Get-ChildItem -LiteralPath $UvExtract -Filter "uv.exe" -File -Recurse | Select-Object -First 1
    if (-not $UvFound) { throw "The verified uv archive did not contain uv.exe." }
    Copy-Item -LiteralPath $UvFound.FullName -Destination $UvPath -Force

    # 2. Install a managed Python 3.13 runtime and create an isolated environment.
    Write-ProgressLine 12 "Installing managed Python 3.13 (no system Python needed)"
    $env:UV_PYTHON_INSTALL_DIR = $PythonRoot
    $env:UV_CACHE_DIR = Join-Path $InstallRoot "uv-cache"
    $env:HF_HOME = Join-Path $InstallRoot "hf-cache"
    Invoke-Native $UvPath @("python", "install", "3.13")
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        Invoke-Native $UvPath @("venv", "--python", "3.13", $VenvRoot)
    }
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        throw "Python 3.13 virtual environment was not created."
    }
    & $VenvPython -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) else 1)"
    if ($LASTEXITCODE -ne 0) { throw "The managed interpreter is not Python 3.13." }

    # 3. Select CUDA 12.6 when requested/available; otherwise install CPU PyTorch.
    $ChosenAccelerator = $Accelerator
    if ($ChosenAccelerator -eq "auto") {
        $NvidiaSmi = Get-Command "nvidia-smi.exe" -ErrorAction SilentlyContinue
        if (-not $NvidiaSmi) { $NvidiaSmi = Get-Command "nvidia-smi" -ErrorAction SilentlyContinue }
        if ($NvidiaSmi) {
            & $NvidiaSmi.Source "-L" 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { $ChosenAccelerator = "cuda126" } else { $ChosenAccelerator = "cpu" }
        } else {
            $ChosenAccelerator = "cpu"
        }
    }

    Write-ProgressLine 20 ("Installing Python dependencies and PyTorch (" + $ChosenAccelerator + ")")
    $Requirements = if ($ChosenAccelerator -eq "cpu") {
        Join-Path $PluginRoot "requirements-cpu.txt"
    } else {
        Join-Path $PluginRoot "requirements.txt"
    }
    try {
        Invoke-Native $UvPath @("pip", "install", "--python", $VenvPython, "-r", $Requirements)
    } catch {
        if ($Accelerator -ne "auto" -or $ChosenAccelerator -ne "cuda126") {
            throw
        }
        Write-ProgressLine 19 "CUDA dependency installation failed; rebuilding a clean CPU environment"
        if (Test-Path -LiteralPath $VenvRoot) {
            Remove-Item -LiteralPath $VenvRoot -Recurse -Force
        }
        Invoke-Native $UvPath @("venv", "--python", "3.13", $VenvRoot)
        $ChosenAccelerator = "cpu"
        $Requirements = Join-Path $PluginRoot "requirements-cpu.txt"
        Write-ProgressLine 20 "Installing CPU dependencies and PyTorch"
        Invoke-Native $UvPath @("pip", "install", "--python", $VenvPython, "-r", $Requirements)
    }

    $Hf = Join-Path $VenvRoot "Scripts\hf.exe"
    if (-not (Test-Path -LiteralPath $Hf -PathType Leaf)) {
        throw "Hugging Face CLI was not installed with huggingface_hub."
    }
    $env:HF_HUB_DISABLE_TELEMETRY = "1"

    # 4. AstrLink Guard. Its INT8 graph depends on the adjacent external data file.
    Write-ProgressLine 34 "Downloading AstrLink Guard INT8 model"
    $AstrRoot = Join-Path $ModelRoot "astrlink"
    Ensure-Directory $AstrRoot
    Invoke-Native $Hf @(
        "download", "QuantumNous/astrlink-guard",
        "--revision", $AstrRevision,
        "--include", "int8/*", "tokenizer.json",
        "--local-dir", $AstrRoot
    )
    $AstrSubdir = Join-Path $AstrRoot "int8"
    if (-not (Test-Path -LiteralPath $AstrSubdir -PathType Container)) {
        throw "AstrLink download did not contain its int8 model directory."
    }
    Get-ChildItem -LiteralPath $AstrSubdir -Force | ForEach-Object {
        Move-Item -LiteralPath $_.FullName -Destination $AstrRoot -Force
    }
    Remove-Item -LiteralPath $AstrSubdir -Recurse -Force
    Assert-File (Join-Path $AstrRoot "model_int8.onnx") 330781 $AstrOnnxSha "AstrLink ONNX graph"
    Assert-File (Join-Path $AstrRoot "model_int8.onnx_data") 37124608 $AstrDataSha "AstrLink external weights"
    Assert-File (Join-Path $AstrRoot "tokenizer.json") 1502881 $AstrTokenizerSha "AstrLink tokenizer"

    # 5. GLiNER2-PII. The model's 1.23 GB Safetensors file is downloaded resumably by hf.
    Write-ProgressLine 49 "Downloading GLiNER2-PII model (about 1.25 GB)"
    $GlinerRoot = Join-Path $ModelRoot "gliner2"
    Ensure-Directory $GlinerRoot
    Invoke-Native $Hf @(
        "download", "fastino/gliner2-privacy-filter-PII-multi",
        "--revision", $GlinerRevision,
        "--include", "config.json", "encoder_config/**", "model.safetensors", "tokenizer.json",
        "--local-dir", $GlinerRoot
    )
    foreach ($required in @("config.json", "model.safetensors", "tokenizer.json", "encoder_config\config.json")) {
        if (-not (Test-Path -LiteralPath (Join-Path $GlinerRoot $required) -PathType Leaf)) {
            throw "GLiNER2 download is incomplete: missing $required"
        }
    }

    # 6. OpenAI Privacy Filter Q8 model, pinned to Magpie's verified upstream revision and SHA-256.
    Write-ProgressLine 72 "Downloading Privacy Filter Q8 weights (about 1.64 GB)"
    Invoke-Native $Hf @(
        "download", "LocalAI-io/privacy-filter-GGUF", "privacy-filter-q8.gguf",
        "--revision", $PrivacyRevision,
        "--local-dir", $ModelRoot
    )
    Assert-File (Join-Path $ModelRoot "privacy-filter-q8.gguf") $PrivacyModelSize $PrivacyModelSha "Privacy Filter Q8 model"

    # 7. Magpie's pf-v5 Windows runtime, with the same SHA-256 pin used by Magpie itself.
    Write-ProgressLine 88 "Downloading and verifying Magpie pf-serve Windows runtime"
    $PfArchive = Join-Path $DownloadsRoot "pf-serve-pf-v5-windows-amd64.zip"
    Download-Verified $PfServeUrl $PfArchive $PfServeSize $PfServeSha "Magpie pf-serve pf-v5"
    $PfExtract = Join-Path $DownloadsRoot "pf-serve-extract"
    if (Test-Path $PfExtract) { Remove-Item $PfExtract -Recurse -Force }
    Expand-Archive -LiteralPath $PfArchive -DestinationPath $PfExtract -Force
    $PfRoot = Join-Path $ModelRoot "pf-serve"
    Ensure-Directory $PfRoot
    $RuntimeFiles = Get-ChildItem -LiteralPath $PfExtract -File -Recurse
    if (-not ($RuntimeFiles | Where-Object { $_.Name -eq "pf-serve.exe" })) {
        throw "The verified Magpie pf-v5 archive did not contain pf-serve.exe."
    }
    # Magpie's own installer extracts every file from this archive beside pf-serve.exe.
    # Keep companion DLLs and runtime files, flattening paths to the same layout.
    foreach ($runtimeFile in $RuntimeFiles) {
        Copy-Item -LiteralPath $runtimeFile.FullName -Destination (Join-Path $PfRoot $runtimeFile.Name) -Force
    }

    # 8. Write the selected profile and run the repository's static doctor.
    Write-ProgressLine 95 "Writing the profile and validating the installation"
    $ProfileFile = Join-Path $PluginRoot ("variants\" + $Profile + "\profile.json")
    if (-not (Test-Path -LiteralPath $ProfileFile -PathType Leaf)) {
        throw "The selected profile template is missing: $ProfileFile"
    }
    Copy-Item -LiteralPath $ProfileFile -Destination (Join-Path $ModelRoot "profile.json") -Force
    Invoke-Native $VenvPython @(
        (Join-Path $PluginRoot "scripts\doctor.py"),
        "--weights-root", $ModelRoot
    )

    $Manifest = [ordered]@{
        installerVersion = $PluginRevision
        installedAtUtc = [DateTime]::UtcNow.ToString("o")
        modelPath = $ModelRoot
        profile = $Profile
        accelerator = $ChosenAccelerator
        python = "3.13"
        uv = $UvVersion
        models = [ordered]@{
            astrlink = $AstrRevision
            gliner2 = $GlinerRevision
            privacyFilter = $PrivacyRevision
            pfServe = "pf-v5"
        }
        checksums = [ordered]@{
            astrlinkOnnx = $AstrOnnxSha
            astrlinkExternalWeights = $AstrDataSha
            astrlinkTokenizer = $AstrTokenizerSha
            privacyFilterQ8 = $PrivacyModelSha
            pfServeArchive = $PfServeSha
            uvArchive = $UvSha
        }
    }
    $ManifestPath = Join-Path $InstallRoot "installer-manifest.json"
    Write-JsonAtomically $ManifestPath $Manifest 8

    $Result = [ordered]@{
        revision = $PluginRevision
        modelPath = $ModelRoot
        profile = $Profile
        accelerator = $ChosenAccelerator
    }
    $ResultPath = Join-Path $InstallRoot "install-result.json"
    Write-JsonAtomically $ResultPath $Result 4

    Write-ProgressLine 100 "All dependencies and all three model backends are installed"
    Write-Output "INSTALL_RESULT:$ResultPath"
    exit 0
}
catch {
    Write-Error ("Automatic installation failed: " + $_.Exception.Message)
    exit 1
}
