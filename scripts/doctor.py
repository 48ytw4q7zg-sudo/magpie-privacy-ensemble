#!/usr/bin/env python3
"""Check the installed Python environment and selected Magpie model directory."""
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
    parser.add_argument("--weights-root", required=True, help="absolute selected model directory")
    parser.add_argument("--python-only", action="store_true", help="skip model file checks")
    args = parser.parse_args()

    root = Path(args.weights_root).expanduser()
    if not root.is_absolute():
        parser.error("--weights-root must be an absolute path")

    errors = 0

    def report(label: str, ok: bool, detail: str) -> None:
        nonlocal errors
        print(f"[{'OK' if ok else 'ERROR'}] {label}: {detail}")
        if not ok:
            errors += 1

    py_ok = sys.version_info[:2] == (3, 13)
    report("Python", py_ok, sys.version.split()[0] + " (required: 3.13.x)")
    for module in ("numpy", "onnxruntime", "tokenizers", "torch", "gliner2", "huggingface_hub"):
        available = importlib.util.find_spec(module) is not None
        report("Python module " + module, available, "installed" if available else "not installed")

    if not args.python_only:
        try:
            profile, config = read_profile(str(root))
            report("profile.json", True, f"{profile}; heavy={config['heavy']}")
        except (OSError, ValueError) as exc:
            report("profile.json", False, str(exc))

        report("model directory", root.is_dir(), str(root))

        def require_file(relative: str, label: str) -> None:
            file = root / relative
            report(label, file.is_file(), str(file))

        require_file("astrlink/model_int8.onnx", "AstrLink ONNX graph")
        require_file("astrlink/model_int8.onnx_data", "AstrLink external weights")
        require_file("astrlink/tokenizer.json", "AstrLink tokenizer")
        require_file("gliner2/config.json", "GLiNER2 config")
        require_file("gliner2/encoder_config/config.json", "GLiNER2 encoder config")
        require_file("gliner2/model.safetensors", "GLiNER2 weights")
        require_file("gliner2/tokenizer.json", "GLiNER2 tokenizer")
        require_file("privacy-filter-q8.gguf", "Privacy Filter Q8 weights")
        pf = root / "pf-serve"
        report("pf-serve executable",
               (pf / "pf-serve.exe").is_file() or (pf / "pf-serve-vulkan.exe").is_file(),
               str(pf))

    print(f"\nSummary: {errors} error(s)")
    if errors:
        print("Fix the required items above and retry installation.")
        return 1
    print("Static checks passed. This diagnostic does not load model weights or run inference.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
