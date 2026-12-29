#!/usr/bin/env python3
"""Check the local Python environment and the selected Magpie model directory."""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT))

from bridge import read_profile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--weights-root",
        required=True,
        help="absolute path to the selected model directory",
    )
    args = parser.parse_args()

    root = Path(args.weights_root).expanduser()
    if not root.is_absolute():
        parser.error("--weights-root must be an absolute path")

    errors = 0
    warnings = 0

    def report(label: str, ok: bool, detail: str, *, warning: bool = False) -> None:
        nonlocal errors, warnings
        state = "OK" if ok else ("WARN" if warning else "ERROR")
        print(f"[{state}] {label}: {detail}")
        if not ok:
            if warning:
                warnings += 1
            else:
                errors += 1

    py_ok = sys.version_info[:2] == (3, 13)
    report("Python", py_ok, sys.version.split()[0] + " (required: 3.13.x)")

    try:
        profile, config = read_profile(str(root))
    except (OSError, ValueError) as exc:
        report("profile.json", False, str(exc))
        print(f"\nSummary: {errors} error(s), {warnings} warning(s)")
        return 1

    report("model directory", root.is_dir(), str(root))
    report("profile", True, f"{profile}; heavy={config['heavy']}")

    def require_file(relative: str, description: str) -> None:
        path = root / relative
        report(description, path.is_file(), str(path))

    def require_module(module: str) -> None:
        available = importlib.util.find_spec(module) is not None
        report(f"Python module {module}", available,
               "installed" if available else "not installed")

    require_module("numpy")
    require_module("onnxruntime")
    require_module("tokenizers")
    require_file("astrlink/model_int8.onnx", "AstrLink ONNX model")
    require_file("astrlink/tokenizer.json", "AstrLink tokenizer")

    if profile in ("balanced", "strict") and config["heavy"]:
        require_module("torch")
        require_module("gliner2")
        require_file("gliner2/config.json", "GLiNER2 config")
        require_file("gliner2/model.safetensors", "GLiNER2 weights")
        require_file("gliner2/tokenizer.json", "GLiNER2 tokenizer")

    if profile == "strict" and config["heavy"]:
        vulkan = root / "pf-serve" / "pf-serve-vulkan.exe"
        cpu = root / "pf-serve" / "pf-serve.exe"
        report("pf-serve executable", vulkan.is_file() or cpu.is_file(),
               str(vulkan if vulkan.is_file() else cpu))
        require_file("privacy-filter-q8.gguf", "Privacy Filter GGUF weights")

    print(f"\nSummary: {errors} error(s), {warnings} warning(s)")
    if errors:
        print("Fix the required items above before selecting this model in Magpie.")
        return 1
    print("Static checks passed. This diagnostic does not load model weights or run inference.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
