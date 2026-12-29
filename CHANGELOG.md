# Changelog

## 0.2.0 - 2026-12-29

### Added
- Python environment setup script for CUDA 12.6 and CPU-only installations.
- Local model and dependency diagnostic command.
- Dependency-free unit tests and Windows/Linux CI.
- Architecture, protocol, and troubleshooting documentation.
- Explicit package file allowlist for Magpie plugin distribution.

### Changed
- Reworked README around supported installation, model placement, profiles, configuration, protocol and privacy boundaries.
- Validated profile fields, numeric limits and boolean values.
- Added bounded protocol reads, UTF-8 validation, request-size caps and span validation.
- Added enforced wait budgets for slow detectors; a timed-out detector is disabled for the rest of the bridge process.
- Improved pf-serve startup validation, response parsing and child-process cleanup.
- Launcher now selects only a Python 3.13 interpreter and reports a clear error otherwise.

### Preserved
- The original LICENSE file and its exact contents.
- The existing four profile templates and their intended behavior.
