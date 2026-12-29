# Changelog

## [Unreleased]

### Fixed
- Mark every occurrence when the GLiNER2 fallback returns entity strings without offsets, preventing repeated copies of the same PII from being left unredacted.

## 0.3.12 - 2026-12-29

### Fixed
- Synchronize the service, UI and page fallback revision to package version 0.3.12; remove stale 0.3.10 fallback metadata.

### Preserved
- Keep the bounded inference-worker and streaming request-body hardening introduced in 0.3.11 unchanged.

## 0.3.11 - 2026-12-29

### Fixed
- Bound slow-detector background workers so timed-out inference cannot create an unbounded thread backlog. A worker slot is released only when the underlying call actually exits.
- Enforce the 64 KiB setup API body limit while consuming the request stream; oversized payloads are cancelled before being fully buffered.

### Tests
- Cover inference-capacity saturation and recovery after timed-out workers finish.
- Cover streamed UTF-8 JSON, malformed bodies and early cancellation of oversized requests.

## 0.3.10 - 2026-12-29

### Fixed
- Make the safe profile a first-class install/runtime option across the PowerShell installer, local service, Magpie registration page and Python bridge.
- Preserve the originally selected profile and accelerator when retrying a failed installation.
- Reject untrusted HTTPS return targets and opaque browser origins; prevent the setup UI from being embedded by arbitrary websites.
- Enable TLS 1.2 for the Windows PowerShell 5.1 download fallback.

### Improved
- Add regression coverage for all shipped profiles, return URL restrictions and version fallback consistency.
- Keep package, installer, page, service, documentation and changelog versions synchronized at main submission 10.
- Remove duplicate historical headings from the changelog.

## 0.3.9 - 2026-12-29

### Fixed
- Correct the changelog version assertion in the Node CI test to compare actual header lines rather than escaped newline text.

## 0.3.8 - 2026-12-29

### Fixed
- Remove the first-run page's dangling stylesheet reference.
- Prevent setup query values from being interpreted as HTML and validate the returned local model path.
- Read PowerShell-generated JSON with or without a UTF-8 BOM and write new installer state as UTF-8 without a BOM.
- Require the complete model/runtime file set before treating an existing installation as ready.

### Improved
- Read the package version from package.json instead of duplicating a hard-coded installer version.
- Preflight at least 8 GB of free disk space before large downloads.
- Automatically rebuild a clean CPU environment when CUDA dependency installation fails in auto mode.
- Add regression tests for BOM handling, complete-install validation and first-run page safety.
- Clarify the Magpie Unofficial discovery listing and market installation lifecycle.

## 0.3.0 - 2026-12-29

### Added
- Magpie-hosted first-run setup page and a loopback-only installation service.
- Automatic managed Python 3.13 and uv installation without requiring system Python.
- Automatic CPU / NVIDIA CUDA 12.6 PyTorch selection.
- Pinned downloads for AstrLink Guard, GLiNER2-PII, Privacy Filter Q8 and Magpie pf-serve.
- SHA-256 verification for the critical runtime and model assets.
- Automatic registration of the installed absolute model path through Magpie page options.
- Progress UI, retry flow and persistent local download caches.
- Node tests for setup URL validation and the Magpie package manifest.

### Changed
- Reworked the README into a first-run automatic installation guide.
- Moved the Python environment and models out of the plugin package into the user's local application data directory.
- Updated dependency pins to the versions used by the installer.
- Added pf-serve Vulkan-to-CPU fallback in the bridge.
- Expanded CI to cover Python, Node and PowerShell script parsing.

### Preserved
- The original LICENSE file and its exact contents.
- The four profile templates and the existing Magpie bridge protocol.
