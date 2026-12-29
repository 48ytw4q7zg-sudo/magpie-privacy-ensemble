# Changelog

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
