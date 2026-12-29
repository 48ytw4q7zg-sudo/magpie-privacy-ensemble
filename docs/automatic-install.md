# First-run automatic installation

Project version: `0.3.10` (main submission 10).

## Find and install from Magpie

The repository has the GitHub topic `magpie-plugin`, so Magpie's Discover view lists it in **Unofficial**. Unofficial means community-discovered and not reviewed or endorsed by Magpie. Search for Privacy Ensemble or install the GitHub repository directly:

~~~powershell
magpie plugin add github:48ytw4q7zg-sudo/magpie-privacy-ensemble
~~~

Magpie intentionally skips npm lifecycle scripts. The package is therefore not allowed to download multi-gigabyte models during package extraction. Instead, the package declares a Magpie host entry and a page. After the plugin has been installed, open its **隐私集成脱敏 / Privacy Ensemble** page; Magpie starts the host, which binds a loopback-only service, and the page opens the local setup wizard. The first page request starts the installer automatically.

## What the installer prepares

The installer checks for Windows 10/11 x64 and at least 8 GB free disk space, downloads a pinned uv executable, installs a private managed Python 3.13 runtime, and creates a plugin-specific virtual environment. It selects CUDA 12.6 when an NVIDIA driver is available; in auto mode, if CUDA dependency installation fails, it recreates the virtual environment and retries with CPU dependencies. An explicitly requested CUDA mode does not silently switch.

It then installs the locked Python packages and downloads all three model backends. The installer supports the four profiles daily, safe, balanced and strict:
- AstrLink Guard INT8 (graph, external data and tokenizer; SHA-256 checked).
- GLiNER2-PII at a pinned Hugging Face revision.
- OpenAI Privacy Filter Q8 (size and SHA-256 checked).
- Magpie pf-v5 Windows x64 runtime (ZIP size and SHA-256 checked, all companion runtime files extracted).

It runs `scripts/doctor.py`, then writes `installer-manifest.json` and `install-result.json` atomically as UTF-8 **without** a BOM. The service also tolerates a BOM in an older installer result, so a previous PowerShell 5.1 installation does not become unreadable.

When the installer succeeds, the setup page returns to the Magpie plugin page. The page validates the selected profile and absolute local model path, then uses `magpie.options.get()` and `magpie.options.set()` to register the model. Registration is idempotent and preserves other model entries.

## Local layout

All downloads and the isolated runtime live outside the plugin package:

~~~text
%LOCALAPPDATA%\\Magpie\\PrivacyEnsemble\\
├─ tools\\uv.exe
├─ python\\
├─ venv\\
├─ downloads\\
├─ uv-cache\\
├─ hf-cache\\
├─ models\\strict\\
│  ├─ profile.json
│  ├─ astrlink\\
│  ├─ gliner2\\
│  ├─ pf-serve\\
│  └─ privacy-filter-q8.gguf
├─ installer-manifest.json
└─ install-result.json
~~~

Partial Hugging Face downloads and completed assets are retained for retry. The plugin bundle does not contain models, Python runtime or downloaded binaries.

## Pinned assets

- uv 0.14.0 Windows x64 archive: SHA-256 pinned in `scripts/setup.ps1`.
- AstrLink Guard v0.1.3 INT8 files: ONNX graph, external data and tokenizer SHA-256 checked.
- GLiNER2-PII revision bb79244: pinned Hub commit; the Hub client handles cached/resumable transfers.
- Privacy Filter Q8 revision 935d86882f4b5dc6e0eef05aae48ae5ba0a82a7a: file size and SHA-256 pinned to Magpie's upstream `internal/pii/pii.go`.
- Magpie pf-v5 Windows x64 ZIP: size and SHA-256 pinned to Magpie's release metadata and `internal/pii/pii.go`.

## Operational boundaries

- Automatic dependency/model installation currently supports Windows 10/11 x64 only.
- No large download starts until the user opens the plugin page in Magpie.
- Closing the page does not cancel the installer; the local host keeps downloading.
- The installer never accepts an arbitrary remote URL from the page; download sources and revisions are pinned in the script.
- The status API binds to `127.0.0.1`, checks Host/Origin, rejects opaque browser origins, disallows arbitrary HTTPS return targets, forbids cross-site framing and requires a per-process random token embedded in the setup page. Retry retains the selected profile and accelerator.
- Model inference is local after installation. This plugin does not upload prompts, PII spans or user files.
