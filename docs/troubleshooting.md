# Troubleshooting

## Python 3.13 was not found

Install Python 3.13 x64 and ensure the Python launcher (py) is available, or ensure python resolves to Python 3.13. The launcher intentionally refuses arbitrary Python versions.

Run:

~~~powershell
py -3.13 --version
~~~

Then recreate the environment if it was created with another Python version:

~~~powershell
Remove-Item -Recurse -Force .\.venv
.\scripts\setup.ps1 -Mode cpu
~~~

## Magpie does not list the model

- Confirm the plugin is enabled.
- Confirm the plugin options contain a models array.
- Check that every model ID is unique and uses lowercase letters, numbers, - or _.
- Check that each path is absolute and exists.
- Check that minScore, if present, is at least 0.5 and less than 1.
- Restart Magpie after changing the bridge, profile or launcher.

## The bridge exits immediately

Run the diagnostic command against the exact model folder selected in Magpie:

~~~powershell
.\.venv\Scripts\python.exe .\scripts\doctor.py --weights-root C:\models\privacy\daily
~~~

AstrLink is the bootstrap detector and is required by all shipped profiles. Confirm its ONNX model and tokenizer files are present and readable.

## GLiNER2 does not load

- Confirm the selected profile is balanced or strict.
- Confirm heavy is not set to false.
- Confirm the local GLiNER2 folder includes its config, weight and tokenizer files.
- Confirm the installed PyTorch and GLiNER2 modules match the chosen requirements file.
- Without CUDA, inference falls back to CPU and can be slower.

## Privacy Filter does not load

- Confirm the profile is strict and heavy is true.
- Confirm privacy-filter-q8.gguf is at the root of the selected model directory.
- Confirm pf-serve-vulkan.exe or pf-serve.exe is in the pf-serve subfolder.
- Try the CPU executable when Vulkan initialization fails.
- Keep the model directory readable and ensure antivirus software has not quarantined the executable.

## Slow detector is disabled after a timeout

The bridge enforces per-request cumulative budgets for GLiNER2 and Privacy Filter. A detector that times out or throws during inference is disabled until Magpie restarts the bridge process. This prevents one stuck inference call from blocking later requests indefinitely.

Try a smaller batch, a lower-latency profile, a smaller model, CPU/GPU runtime changes, or a higher budget (up to 30 seconds). A higher budget increases the time the masking request may wait.

## Results differ from the upstream model

The adapter only forwards the six configured Magpie labels. It also rejects invalid spans and removes overlaps. The adapter currently ignores raw AstrLink IP, URL and date tags. Differences are expected when comparing raw model output with the final Magpie spans.

## Logs and privacy

The bridge logs status and errors to stderr. Do not enable ad-hoc input logging for debugging. Never paste real PII, access tokens, passwords or customer data into a public issue.
