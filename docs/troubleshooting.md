# Troubleshooting

## The plugin is installed but no model appears

Open the plugin page 隐私集成脱敏 in Magpie. The page starts the first-run installer. The page returns to Magpie and registers the model path through the page options API when installation succeeds. Then open Settings → Privacy & Security and select Privacy Ensemble.

If the page reports that Magpie cannot register model options, update Magpie. This plugin requires the magpie.page.service and magpie.options.get/set page bridge, plus magpie.privacyModels.

## Download fails

Check that the machine can reach GitHub Releases, PyPI/PyTorch and Hugging Face through its network/proxy configuration. Reopen the plugin page and click Retry. Retry keeps the profile and accelerator selected for the current installation. The Hugging Face CLI and the runtime downloader keep partial files where possible; verified files are not downloaded again.

If a specific file repeatedly fails SHA-256 verification, do not disable verification or use an unrelated mirror. Remove only the failed .part or archive in the local downloads folder and retry.

## Not enough disk space

The installer downloads all three model backends even when the user later selects a lighter profile. Free at least 8 GB before starting; the model directory and Python environment remain outside the Magpie plugin package.

## CUDA is unavailable

Automatic mode installs CUDA 12.6 PyTorch only when nvidia-smi detects an NVIDIA driver. Otherwise it installs CPU PyTorch. If CUDA is installed but not usable at inference time, PyTorch falls back to CPU when GLiNER2 initializes. The plugin remains functional, with lower throughput.

## Privacy Filter does not start

The bridge tries pf-serve-vulkan first and falls back to pf-serve CPU if Vulkan startup fails. Check Windows security software quarantine and the model file privacy-filter-q8.gguf. Do not download a random pf-serve executable from an unofficial website.

## Model path or Python environment is missing

The model launcher uses the managed Python under the Magpie local application data directory. If that folder was removed or cleaned by a disk utility, reopen the plugin page and retry setup. The installer verifies the full model file set before writing install-result.json.

## Unsupported platform

Automatic setup is Windows x64 only in this release. The package does not install Linux/macOS pf-serve binaries.
