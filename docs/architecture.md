# Architecture

## Components

The plugin is a single Magpie external privacy-model launcher. It does not create a JavaScript plugin host.

- scripts/run.cmd locates a Python 3.13 interpreter and starts bridge.py.
- bridge.py loads the selected model directory and speaks the Magpie pf-serve protocol.
- AstrLink Guard is the mandatory, fast bootstrap detector and runs through ONNX Runtime on CPU.
- GLiNER2-PII is loaded in the background after the first response. It uses CUDA when PyTorch reports a usable CUDA device.
- OpenAI Privacy Filter is also loaded in the background and communicates with its local pf-serve executable.
- variants/*/profile.json selects a detector set and inference budgets.

## Request flow

1. Read and validate the model profile.
2. Load AstrLink before the handshake. If it cannot load, exit rather than claim that a usable model is running.
3. Emit one JSON hello line to stdout.
4. Read a request count and each UTF-8 text payload.
5. Batch AstrLink token windows across texts.
6. Run slow detectors within their cumulative per-request budgets. At most four timed-out inference calls may remain active; each retains its worker slot until it actually exits, preventing repeated timeouts from creating unbounded threads. A fifth concurrent call fails closed with a capacity-saturated timeout.
7. Validate label, confidence, byte offsets and overlap; encode one response frame.
8. Write diagnostics only to stderr.

## Merge policy

Candidates with invalid labels, invalid offsets, non-finite scores or scores outside [0, 1] are discarded. Remaining spans are sorted by descending confidence, then start position and descending span length. A candidate that overlaps an already accepted span is discarded. Output order is ascending by byte start.

This intentionally favors a single unambiguous replacement span over overlapping labels. It may discard a valid nested entity, so it should be revisited only with explicit Magpie placeholder semantics and regression tests.

## Resource limits

The protocol reader refuses batches above 256 texts, individual texts above 1 MiB and aggregate request bodies above 4 MiB. Slow detectors are skipped on texts above 20,000 bytes or batches above 40 texts. At most 512 spans are returned per text. The local setup HTTP service enforces its 64 KiB JSON limit during streaming reads, cancelling an oversized body before buffering it in full.

These are defensive application limits, not statements about Magpie's own maximum request size.
