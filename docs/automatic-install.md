# First-run automatic installation

## Lifecycle

Magpie's plugin installer intentionally skips npm lifecycle scripts. This plugin therefore does not use postinstall to execute PowerShell or download gigabytes during package extraction.

The package declares both a host module and a Magpie page. Magpie starts the host when the page is opened; the host binds a loopback-only service and the page navigates to that service. The service starts the installer automatically on the first page request.

The installer downloads a managed uv executable, Python 3.13, the selected PyTorch runtime, all Python dependencies, the three model assets, and Magpie's pf-v5 Windows runtime. It checks pinned SHA-256 values where available, runs scripts/doctor.py, and writes a single atomic install-result.json.

The setup page polls an authenticated local endpoint. When the installer succeeds it navigates back to the original Magpie plugin page. That page calls magpie.options.get() and magpie.options.set() to register the absolute model directory in the models option. Registration is idempotent: the page checks the saved model entry before changing plugin options, preventing redundant writes when Magpie restarts the host.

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

Partial downloads are kept in the Hugging Face local cache and .part files. The retry operation is safe to repeat. The plugin bundle itself never contains the models, Python runtime or downloaded executables.

## Pinned assets

- uv 0.14.0 Windows x64 archive: SHA-256 pinned in scripts/setup.ps1.
- AstrLink Guard v0.1.3 INT8 files: ONNX graph, external data and tokenizer SHA-256 checked.
- GLiNER2-PII revision bb79244: pinned Hub commit; the Hub client handles resumable transfers.
- Privacy Filter Q8 revision 935d86882f4b5dc6e0eef05aae48ae5ba0a82a7a: file size and SHA-256 pinned to Magpie's upstream internal/pii/pii.go.
- Magpie pf-v5 Windows x64 zip: SHA-256 and size pinned to Magpie's release metadata and internal/pii/pii.go.

## Operational boundaries

- Windows 10/11 x64 is the only automatic-install target in this release.
- No download is started until the user opens the plugin page in Magpie.
- Closing the page does not cancel the installer; the local host keeps downloading.
- The installer never accepts an arbitrary remote URL from the page. Only the pinned assets above are downloaded.
- The status API is bound to 127.0.0.1, checks Host/Origin, and requires a per-process random token embedded in the page response.
- Model inference is offline after the assets are installed. No prompts, PII spans or user files are uploaded by this plugin.
