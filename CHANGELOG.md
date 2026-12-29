# Changelog

## 0.3.9 - 2026-12-29

### Fixed
- Correct the changelog version assertion in the Node CI test to compare actual header lines rather than escaped newline text.

## 0.3.8 - 2026-12-29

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
