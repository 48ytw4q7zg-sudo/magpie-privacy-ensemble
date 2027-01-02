"""Magpie privacy-model bridge: AstrLink (zh/en) + GLiNER2 + Privacy Filter.

Speaks Magpie's little-endian framing on stdin/stdout. One JSON line (hello)
on stdout after loading, then request/response frames. Nothing else may be
written to stdout; diagnostics go to stderr.

Usage: bridge.py <weights-root>
  <root>/astrlink/{model_int8.onnx, model_int8.onnx_data, tokenizer.json}
  <root>/gliner2/{config.json, model.safetensors, tokenizer.json}
  <root>/pf-serve/pf-serve.exe + <root>/privacy-filter-q8.gguf
"""
import atexit
import html
import json
import math
import os
import queue
import re
import struct
import subprocess
import threading
import sys
import time
from urllib.parse import unquote
from collections import deque

ALLOWED = {
    "private_person", "private_address", "private_phone",
    "private_email", "account_number", "secret",
}

GLINER_LABELS = {
    "person": "private_person", "name": "private_person",
    "email": "private_email", "email_address": "private_email",
    "phone": "private_phone", "phone_number": "private_phone",
    "address": "private_address", "location": "private_address",
    "credit_card": "account_number", "card_number": "account_number",
    "bank_account": "account_number", "account_number": "account_number",
    "iban": "account_number",
    "password": "secret", "secret": "secret", "api_key": "secret",
    "access_token": "secret", "private_key": "secret",
}


GLINER_KINDS = {
    "private_person", "private_address", "private_email", "private_phone",
}


def char_to_byte(text):
    """Char index -> UTF-8 byte offset, for tokenizers/GliNER2 char offsets."""
    out = [0]
    n = 0
    for ch in text:
        n += len(ch.encode("utf-8"))
        out.append(n)
    return out



def redact_log_message(message):
    """Remove common credentials, contact identifiers, and user-home paths from diagnostics."""
    value = str(message)
    # Logs may contain URL-encoded or HTML-escaped input from upstream systems.
    # Decode a bounded number of layers before matching so encoding cannot hide PII.
    for _ in range(2):
        decoded = html.unescape(unquote(value))
        if decoded == value:
            break
        value = decoded
    # Avoid treating prose such as "Bearer authentication" as a credential.
    value = re.sub(
        r"(?i)\bBearer\s+(?!authentication\b|authorization\b|credentials?\b)"
        r"[A-Za-z0-9._~+/-]{12,}=*",
        "Bearer <redacted>", value,
    )
    value = re.sub(
        r"\b(sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|xox[baprs]-[A-Za-z0-9-]{10,})\b",
        "<redacted-key>", value,
    )
    # Only redact an explicit key/value assignment, not natural-language
    # phrases such as "secret sauce" or "token budget".
    value = re.sub(
        r"(?i)\b(password|passphrase|token|secret|api[_-]?key)(\s*[:=]\s*)(?:\"[^\"]{4,}\"|'[^']{4,}'|[^\s,;]{4,})",
        r"\1\2<redacted>", value,
    )
    value = re.sub(
        r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        "<redacted-email>", value,
    )
    value = re.sub(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)", "<redacted-phone>", value)
    value = re.sub(
        r"(?<!\d)(?:\+?1[\s.-]?)?(?:\([2-9]\d{2}\)|[2-9]\d{2})[\s.-]?[2-9]\d{2}[\s.-]?\d{4}(?!\d)",
        "<redacted-phone>", value,
    )
    value = re.sub(
        r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
        r"(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}(?![\d.])",
        "<redacted-ip>", value,
    )
    value = re.sub(r"[A-Za-z]:\\Users\\[^\s\"']+", "<USER_HOME>", value)
    value = re.sub(r"/(Users|home)/[^\s\"']+", "<USER_HOME>", value)
    return value


def log(msg):
    try:
        # Detector exceptions may include fragments of the input document.
        # Always sanitize at the single diagnostic-output boundary.
        sys.stderr.write("bridge: %s\n" % redact_log_message(msg))
        sys.stderr.flush()
    except Exception:
        pass


MAX_HELLO_BYTES = 64 * 1024
MAX_REQUEST_TEXTS = 256
MAX_TEXT_BYTES = 1024 * 1024
MAX_TOTAL_REQUEST_BYTES = 4 * 1024 * 1024
MAX_SPANS_PER_TEXT = 512


def cap_spans_fail_closed(spans, text_byte_length):
    """Cap protocol output without silently exposing entities beyond the span limit.

    When more than 512 entities are found, preserve the first 511 precise spans
    and conservatively redact the remainder of the document as one secret span.
    """
    ordered = sorted(spans, key=lambda span: (span["start"], span["end"]))
    if len(ordered) <= MAX_SPANS_PER_TEXT:
        return ordered
    tail_start = ordered[MAX_SPANS_PER_TEXT - 1]["start"]
    if not (0 <= tail_start < text_byte_length):
        raise ValueError("span overflow cannot be represented safely")
    return ordered[:MAX_SPANS_PER_TEXT - 1] + [{
        "start": tail_start,
        "end": text_byte_length,
        "score": 1.0,
        "label": "secret",
    }]


def read_exact(stream, size):
    """Read exactly size bytes or raise EOFError; never accept short frames."""
    if size < 0:
        raise ValueError("negative protocol field length")
    result = bytearray()
    while len(result) < size:
        chunk = stream.read(size - len(result))
        if not chunk:
            raise EOFError("unexpected end of protocol stream")
        result.extend(chunk)
    return bytes(result)


def read_optional_exact(stream, size):
    """Read a frame header; return None only for clean EOF before any byte."""
    if size < 0:
        raise ValueError("negative protocol field length")
    if size == 0:
        return b""
    first = stream.read(1)
    if not first:
        return None
    return first + read_exact(stream, size - 1)


MAX_INFERENCE_WORKERS = 4
_INFERENCE_SLOTS = threading.BoundedSemaphore(MAX_INFERENCE_WORKERS)


def run_with_timeout(fn, timeout, detector_name):
    """Bound background inference workers even when Python cannot cancel a timeout."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise TimeoutError("%s has an invalid request budget" % detector_name)
    timeout = float(timeout)
    if not math.isfinite(timeout) or timeout <= 0:
        raise TimeoutError("%s budget exhausted" % detector_name)

    deadline = time.monotonic() + timeout
    if not _INFERENCE_SLOTS.acquire(timeout=timeout):
        raise TimeoutError("%s inference capacity is saturated" % detector_name)

    result = queue.Queue(maxsize=1)

    def invoke():
        try:
            result.put((True, fn()))
        except BaseException as exc:
            result.put((False, exc))
        finally:
            # A timed-out function may keep running; its slot remains occupied
            # until the actual inference exits, so repeated timeouts cannot spawn
            # an unbounded number of background threads.
            _INFERENCE_SLOTS.release()

    worker = threading.Thread(target=invoke, name="privacy-%s" % detector_name,
                              daemon=True)
    try:
        worker.start()
    except BaseException:
        _INFERENCE_SLOTS.release()
        raise

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("%s exceeded its %.2fs request budget" %
                           (detector_name, timeout))
    try:
        succeeded, value = result.get(timeout=remaining)
    except queue.Empty as exc:
        raise TimeoutError("%s exceeded its %.2fs request budget" %
                           (detector_name, timeout)) from exc
    if not succeeded:
        raise value
    return value


class AstrLink:
    """int8 ONNX guard: 21 BIO labels, 510-token windows, byte offsets."""

    LABELS = [
        "O", "B-email", "I-email", "B-phone", "I-phone", "B-account",
        "I-account", "B-payment_card", "I-payment_card", "B-ip_address",
        "I-ip_address", "B-url", "I-url", "B-common_secret",
        "I-common_secret", "B-private_address", "I-private_address",
        "B-private_date", "I-private_date", "B-private_person",
        "I-private_person",
    ]
    KIND = {
        "email": "private_email", "phone": "private_phone",
        "account": "account_number", "payment_card": "account_number",
        "common_secret": "secret", "private_address": "private_address",
        "private_person": "private_person",
    }
    WINDOW, OVERLAP, THRESHOLD = 510, 128, 0.8

    def __init__(self, root, threshold=None):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.sess = ort.InferenceSession(
            os.path.join(root, "model_int8.onnx"),
            providers=["CPUExecutionProvider"],
        )
        self.tok = Tokenizer.from_file(os.path.join(root, "tokenizer.json"))
        self.names = [i.name for i in self.sess.get_inputs()]
        self.threshold = float(threshold if threshold is not None else self.THRESHOLD)

    def _encode(self, text):
        enc = self.tok.encode(text)
        return enc.ids, enc.offsets

    def _decode(self, text, ids, offsets, logits, c2b):
        np = self.np
        spans = []
        cur = None
        for i, (lab, off) in enumerate(zip(ids, offsets)):
            row = logits[i]
            mx = row.max()
            prob = float(1.0 / np.exp(row - mx).sum())
            tag = self.LABELS[int(row.argmax())]
            if not (0 <= off[0] < len(c2b) and 0 <= off[1] < len(c2b)):
                if cur:
                    spans.append(cur)
                    cur = None
                continue
            a, b = c2b[off[0]], c2b[off[1]]
            if a == b or tag == "O":
                if cur:
                    spans.append(cur)
                    cur = None
                continue
            prefix, kind = tag.split("-", 1)
            if kind not in self.KIND:
                if cur:
                    spans.append(cur)
                    cur = None
                continue
            if prefix == "B" or cur is None or cur[2] != kind:
                if cur:
                    spans.append(cur)
                cur = [a, b, kind, prob]
            else:
                cur[1] = max(cur[1], b)
                cur[3] = min(cur[3], prob)
        if cur:
            spans.append(cur)
        out = []
        for a, b, kind, score in spans:
            if score < self.threshold:
                continue
            out.append({"start": a, "end": b, "score": score,
                        "label": self.KIND[kind]})
        return out

    BATCH = 16

    def find(self, text):
        ids, offsets = self._encode(text)
        if not ids:
            return []
        step = self.WINDOW - self.OVERLAP
        c2b = char_to_byte(text)
        starts = list(range(0, len(ids), step))
        spans = []
        for i in range(0, len(starts), self.BATCH):
            group = starts[i:i + self.BATCH]
            chunks = [ids[s:s + self.WINDOW] for s in group]
            width = max(len(c) for c in chunks)
            arr = self.np.zeros((len(chunks), width), dtype=self.np.int64)
            mask = self.np.zeros((len(chunks), width), dtype=self.np.int64)
            for row, chunk in enumerate(chunks):
                arr[row, :len(chunk)] = chunk
                mask[row, :len(chunk)] = 1
            feed = {"input_ids": arr}
            if "attention_mask" in self.names:
                feed["attention_mask"] = mask
            if "token_type_ids" in self.names:
                feed["token_type_ids"] = self.np.zeros((len(chunks), width), dtype=self.np.int64)
            logits = self.sess.run(None, feed)[0]
            for row, start in enumerate(group):
                chunk = chunks[row]
                spans.extend(self._decode(text, chunk, offsets[start:start + len(chunk)],
                                          logits[row][:len(chunk)], c2b))
        return spans

    def find_many(self, texts):
        """Batch windows across texts: one ONNX run per BATCH windows."""
        step = self.WINDOW - self.OVERLAP
        jobs = []
        prepared = []
        for ti, text in enumerate(texts):
            ids, offsets = self._encode(text)
            prepared.append((len(text.encode("utf-8")), char_to_byte(text)))
            if not ids:
                continue
            for start in range(0, len(ids), step):
                jobs.append((ti, start, ids[start:start + self.WINDOW],
                             offsets[start:start + self.WINDOW]))
        out = [[] for _ in texts]
        for i in range(0, len(jobs), self.BATCH):
            group = jobs[i:i + self.BATCH]
            width = max(len(j[2]) for j in group)
            arr = self.np.zeros((len(group), width), dtype=self.np.int64)
            mask = self.np.zeros((len(group), width), dtype=self.np.int64)
            for row, job in enumerate(group):
                arr[row, :len(job[2])] = job[2]
                mask[row, :len(job[2])] = 1
            feed = {"input_ids": arr}
            if "attention_mask" in self.names:
                feed["attention_mask"] = mask
            if "token_type_ids" in self.names:
                feed["token_type_ids"] = self.np.zeros((len(group), width), dtype=self.np.int64)
            logits = self.sess.run(None, feed)[0]
            for row, (ti, start, chunk, offs) in enumerate(group):
                out[ti].extend(self._decode(texts[ti], chunk, offs,
                                            logits[row][:len(chunk)], prepared[ti][1]))
        return out


class Gliner2:
    """GLiNER2 extractor. Returns label->values; spans recovered by search."""

    THRESHOLD = 0.7

    def __init__(self, root):
        import torch
        torch.set_num_threads(2)
        from gliner2 import GLiNER2

        self.model = GLiNER2.from_pretrained(root)
        if torch.cuda.is_available():
            self.model = self.model.cuda()
        self.labels = sorted(GLINER_LABELS)

    def find(self, text):
        if not any("a" <= ch.lower() <= "z" for ch in text):
            return []
        res = self.model.extract_entities(
            text, self.labels, threshold=self.THRESHOLD, include_spans=True,
        )
        spans = []
        c2b = char_to_byte(text)
        ents = res.get("entities", res) if isinstance(res, dict) else res
        if isinstance(ents, dict):
            for label, values in ents.items():
                kind = GLINER_LABELS.get(str(label).lower())
                if kind not in GLINER_KINDS:
                    continue
                for v in values or []:
                    if isinstance(v, dict):
                        a = int(v.get("start", -1))
                        b = int(v.get("end", -1))
                        a = c2b[a] if 0 <= a < len(c2b) else -1
                        b = c2b[b] if 0 <= b < len(c2b) else -1
                        sc = float(v.get("score", 1.0))
                        self._add(spans, a, b, sc, kind)
                        continue
                    s = str(v)
                    if not s:
                        continue
                    # String-only GLiNER responses do not provide offsets.
                    # Mark every occurrence, not only the first one: duplicate PII
                    # in the same prompt must not leave later copies unredacted.
                    offset = 0
                    while True:
                        a = text.find(s, offset)
                        if a < 0:
                            break
                        self._add(spans, c2b[a], c2b[a + len(s)], 0.9, kind)
                        offset = a + 1
        raw = text.encode("utf-8")
        kept = []
        for sp in spans:
            v = raw[sp["start"]:sp["end"]].decode("utf-8", "ignore")
            if sp["label"] in ("private_person", "private_address"):
                # GLiNER2 tags ordinary lowercase words at score 1.0; a name or
                # a street starts with a capital and is not a single short word.
                if len(v) < 4 or not v[:1].isupper():
                    continue
            if any(k["label"] == sp["label"] and k["start"] <= sp["start"]
                   and sp["end"] <= k["end"] and (k["end"] - k["start"]) > (sp["end"] - sp["start"])
                   for k in kept):
                continue
            kept = [k for k in kept if not (k["label"] == sp["label"]
                    and sp["start"] <= k["start"] and k["end"] <= sp["end"])]
            kept.append(sp)
        return kept

    @staticmethod
    def _add(spans, a, b, sc, kind):
        if 0 <= a < b <= 1 << 30:
            spans.append({"start": a, "end": b, "score": sc, "label": kind})


class PrivacyFilter:
    """pf-serve over framed stdio; hello line then little-endian u32 frames."""

    STARTUP_TIMEOUT = 30.0

    def __init__(self, exe, weights):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.p = subprocess.Popen(
            [exe, weights], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=flags,
        )
        self._lock = threading.Lock()
        line_result = queue.Queue(maxsize=1)

        def read_hello():
            try:
                line_result.put((True, self.p.stdout.readline(MAX_HELLO_BYTES + 1)))
            except BaseException as exc:
                line_result.put((False, exc))

        threading.Thread(target=read_hello, name="privacy-pf-hello",
                         daemon=True).start()
        try:
            ok, line = line_result.get(timeout=self.STARTUP_TIMEOUT)
        except queue.Empty as exc:
            self.stop()
            raise TimeoutError("pf-serve did not send its hello line within %.0fs"
                               % self.STARTUP_TIMEOUT) from exc
        if not ok:
            self.stop()
            raise RuntimeError("pf-serve hello could not be read") from line
        if not line or len(line) > MAX_HELLO_BYTES or not line.endswith(b"\n"):
            self.stop()
            raise RuntimeError("pf-serve returned an empty or oversized hello line")
        try:
            hello = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.stop()
            raise RuntimeError("pf-serve returned invalid hello JSON") from exc
        if not isinstance(hello, dict) or hello.get("error") or not hello.get("device"):
            self.stop()
            raise RuntimeError("pf-serve hello: %s" % hello)
        self.hello = hello
        log("pf-serve on %s in %sms" % (hello["device"], hello.get("ms")))

    def find(self, text):
        body = text.encode("utf-8")
        if len(body) > MAX_TEXT_BYTES:
            return []
        with self._lock:
            if self.p.poll() is not None:
                raise RuntimeError("pf-serve is no longer running")
            self.p.stdin.write(struct.pack("<II", 1, len(body)) + body)
            self.p.stdin.flush()
            status = struct.unpack("<I", read_exact(self.p.stdout, 4))[0]
            if status == 1:
                n = struct.unpack("<I", read_exact(self.p.stdout, 4))[0]
                if n > MAX_HELLO_BYTES:
                    raise RuntimeError("pf-serve error message exceeds protocol limit")
                message = read_exact(self.p.stdout, n).decode("utf-8", "replace")
                raise RuntimeError("pf-serve error: %s" % message[:200])
            if status != 0:
                raise RuntimeError("pf-serve returned invalid status %d" % status)
            n = struct.unpack("<I", read_exact(self.p.stdout, 4))[0]
            if n > min(MAX_SPANS_PER_TEXT, len(body) + 1):
                raise RuntimeError("pf-serve returned an implausible span count")
            spans = []
            for _ in range(n):
                a, b = struct.unpack("<II", read_exact(self.p.stdout, 8))
                sc = struct.unpack("<f", read_exact(self.p.stdout, 4))[0]
                ln = read_exact(self.p.stdout, 1)[0]
                label = read_exact(self.p.stdout, ln).decode("utf-8", "replace")
                if (label in ALLOWED and 0 <= a < b <= len(body)
                        and math.isfinite(sc) and 0.0 <= sc <= 1.0):
                    spans.append({"start": a, "end": b, "score": sc,
                                  "label": label})
            return spans

    def stop(self):
        process = getattr(self, "p", None)
        if process is None:
            return
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=2)
        except Exception:
            pass
        for pipe in (process.stdin, process.stdout):
            try:
                if pipe:
                    pipe.close()
            except Exception:
                pass

class RollingLatencyStats:
    """Bounded rolling request-latency sample with interpolated percentiles."""

    def __init__(self, capacity=512):
        if isinstance(capacity, bool) or int(capacity) < 1:
            raise ValueError("capacity must be a positive integer")
        self._samples = deque(maxlen=int(capacity))
        self._lock = threading.Lock()

    def add(self, seconds):
        value = float(seconds)
        if not math.isfinite(value) or value < 0:
            return
        with self._lock:
            self._samples.append(value)

    @staticmethod
    def _percentile(values, fraction):
        if not values:
            return None
        ordered = sorted(values)
        position = (len(ordered) - 1) * fraction
        lower = int(position)
        upper = min(len(ordered) - 1, lower + 1)
        weight = position - lower
        return ordered[lower] * (1 - weight) + ordered[upper] * weight

    def snapshot(self):
        with self._lock:
            values = list(self._samples)
        return {
            "samples": len(values),
            "p50_ms": round(self._percentile(values, 0.50) * 1000, 2) if values else None,
            "p95_ms": round(self._percentile(values, 0.95) * 1000, 2) if values else None,
            "p99_ms": round(self._percentile(values, 0.99) * 1000, 2) if values else None,
            "max_ms": round(max(values) * 1000, 2) if values else None,
        }


def find_chunked_with_budget(detector, text, budget_seconds, detector_name,
                              window_chars=8000, overlap_chars=512):
    """Run a detector in overlapping text windows and return absolute UTF-8 byte spans."""
    if (isinstance(budget_seconds, bool)
            or not isinstance(budget_seconds, (int, float))
            or not math.isfinite(float(budget_seconds))
            or budget_seconds <= 0):
        raise TimeoutError("%s has an invalid document budget" % detector_name)
    if (isinstance(window_chars, bool) or not isinstance(window_chars, int)
            or isinstance(overlap_chars, bool) or not isinstance(overlap_chars, int)
            or window_chars < 1 or overlap_chars < 0 or overlap_chars >= window_chars):
        raise ValueError("invalid text window configuration")
    if len(text) <= window_chars:
        return run_with_timeout(lambda: detector.find(text), budget_seconds, detector_name)

    # Keep enough context for bounded long-form secrets / identifiers that cross
    # a window boundary. The effective overlap is at least one quarter of the
    # window, capped at 2,048 characters; the request-wide deadline still applies.
    effective_overlap = max(overlap_chars, min(2048, window_chars // 4))
    effective_overlap = min(effective_overlap, window_chars - 1)
    deadline = time.monotonic() + float(budget_seconds)
    step = window_chars - effective_overlap
    offset_bytes = 0
    start = 0
    spans = []
    while start < len(text):
        end = min(len(text), start + window_chars)
        chunk = text[start:end]
        remaining = deadline - time.monotonic()

        def fail_closed_tail():
            # Never discard completed-window detections when a later window
            # times out or errors. A span crossing the current window boundary
            # starts before offset_bytes, so move the conservative tail start
            # back to cover the complete crossing entity.
            text_byte_length = len(text.encode("utf-8"))
            crossing_starts = [
                span["start"] for span in spans
                if span["start"] < offset_bytes < span["end"]
            ]
            tail_start = min([offset_bytes, *crossing_starts])
            if not 0 <= tail_start < text_byte_length:
                raise ValueError("chunk failure tail cannot be represented safely")
            spans.append({
                "start": tail_start,
                "end": text_byte_length,
                "score": 1.0,
                "label": "secret",
            })

        if remaining <= 0:
            fail_closed_tail()
            break
        try:
            found = run_with_timeout(
                lambda chunk=chunk: detector.find(chunk), remaining, detector_name,
            )
        except Exception:
            # The caller may continue with other detectors, but this detector's
            # partial scan must not be silently dropped and reported as complete.
            fail_closed_tail()
            break
        chunk_bytes = len(chunk.encode("utf-8"))
        for span in found or []:
            try:
                local_start = int(span["start"])
                local_end = int(span["end"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if 0 <= local_start < local_end <= chunk_bytes:
                spans.append({
                    **span,
                    "start": offset_bytes + local_start,
                    "end": offset_bytes + local_end,
                })
                if len(spans) >= MAX_SPANS_PER_TEXT * 2:
                    break
        if end == len(text) or len(spans) >= MAX_SPANS_PER_TEXT * 2:
            break
        advance = min(step, len(text) - start)
        offset_bytes += len(text[start:start + advance].encode("utf-8"))
        start += advance

    return cap_spans_fail_closed(merge([spans]), len(text.encode("utf-8")))


def merge(per_detector):
    """Merge valid spans; higher confidence wins, then the longer span."""
    flat = []
    for spans in per_detector:
        for span in spans:
            if not isinstance(span, dict):
                continue
            try:
                start = int(span["start"])
                end = int(span["end"])
                score = float(span["score"])
                label = str(span["label"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (label not in ALLOWED or start < 0 or end <= start
                    or not math.isfinite(score) or not 0.0 <= score <= 1.0):
                continue
            flat.append({"start": start, "end": end, "score": score,
                         "label": label})
    flat.sort(key=lambda span: (-span["score"], span["start"],
                                -(span["end"] - span["start"])))
    kept = []
    for span in flat:
        if any(span["start"] < other["end"] and other["start"] < span["end"]
               for other in kept):
            continue
        kept.append(span)
    kept.sort(key=lambda span: span["start"])
    return kept


PROFILES = {
    "daily": ("astrlink",),
    "safe": ("astrlink",),
    "balanced": ("astrlink", "gliner2"),
    "strict": ("astrlink", "gliner2", "privacy-filter"),
}

# Per-request ceilings for the slow detectors, in seconds.
CAPS = {"gliner2": 2.0, "privacy-filter": 4.0}
PROFILE_FIELDS = {"profile", "threshold", "gliner2Budget", "pfBudget", "heavy"}


def validate_profile(data):
    """Validate profile.json and return its normalized profile and values."""
    if not isinstance(data, dict):
        raise ValueError("profile.json must contain a JSON object")
    unknown = set(data) - PROFILE_FIELDS
    if unknown:
        raise ValueError("unknown profile field(s): %s" %
                         ", ".join(sorted(unknown)))
    raw_profile = data.get("profile", "daily")
    if not isinstance(raw_profile, str):
        raise ValueError("profile must be a string")
    profile = raw_profile.lower()
    if profile not in PROFILES:
        raise ValueError("profile must be one of: %s" %
                         ", ".join(sorted(PROFILES)))
    normalized = {"profile": profile}

    raw_threshold = data.get("threshold", AstrLink.THRESHOLD)
    if isinstance(raw_threshold, bool) or not isinstance(raw_threshold, (int, float)):
        raise ValueError("threshold must be a number between 0 and 1")
    threshold = float(raw_threshold)
    if not math.isfinite(threshold) or not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be a finite number between 0 and 1")
    normalized["threshold"] = threshold

    for key, default in (("gliner2Budget", CAPS["gliner2"]),
                         ("pfBudget", CAPS["privacy-filter"])):
        raw_budget = data.get(key, default)
        if isinstance(raw_budget, bool) or not isinstance(raw_budget, (int, float)):
            raise ValueError("%s must be a number between 0 and 30" % key)
        budget = float(raw_budget)
        if not math.isfinite(budget) or not 0.0 <= budget <= 30.0:
            raise ValueError("%s must be a finite number between 0 and 30" % key)
        normalized[key] = budget

    heavy = data.get("heavy", True)
    if not isinstance(heavy, bool):
        raise ValueError("heavy must be true or false")
    normalized["heavy"] = heavy
    return profile, normalized


def read_profile(root):
    path = os.path.join(root, "profile.json")
    if not os.path.isfile(path):
        log("profile.json missing; using the lightweight daily profile")
        return validate_profile({"profile": "daily"})
    try:
        with open(path, encoding="utf-8") as profile_file:
            data = json.load(profile_file)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("cannot read profile.json: %s" % exc) from exc
    return validate_profile(data)


def main():
    root = (sys.argv[1] if len(sys.argv) > 1 else
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "weights"))
    try:
        profile, cfg = read_profile(root)
    except ValueError as exc:
        log("invalid model profile: %s" % exc)
        return 2

    caps = {
        "gliner2": cfg["gliner2Budget"],
        "privacy-filter": cfg["pfBudget"],
    }
    wanted = PROFILES[profile]
    detectors = []
    lock = threading.Lock()
    finished = [0]
    shutdown = threading.Event()
    first_done = threading.Event()

    def add(name, fn):
        try:
            started = time.perf_counter()
            detector = fn()
            with lock:
                keep = not shutdown.is_set()
                if keep:
                    detectors.append((name, detector))
            if keep:
                log("%s loaded in %.1fs" % (name, time.perf_counter() - started))
            elif hasattr(detector, "stop"):
                detector.stop()
        except Exception as exc:
            log("%s unavailable: %s" % (name, exc))
        finally:
            with lock:
                finished[0] += 1

    ast = os.path.join(root, "astrlink")
    gl = os.path.join(root, "gliner2")
    pf_dir = os.path.join(root, "pf-serve")
    pf_candidates = [
        os.path.join(pf_dir, "pf-serve-vulkan.exe"),
        os.path.join(pf_dir, "pf-serve.exe"),
    ]
    pf_candidates = [candidate for candidate in pf_candidates if os.path.isfile(candidate)]
    gguf = os.path.join(root, "privacy-filter-q8.gguf")

    slow_jobs = []
    if "astrlink" in wanted and os.path.isdir(ast):
        add("astrlink", lambda: AstrLink(ast, cfg["threshold"]))
    if cfg["heavy"] and "gliner2" in wanted and os.path.isfile(os.path.join(gl, "model.safetensors")):
        def make_gliner2():
            detector = Gliner2(gl)
            detector.find("Contact Alice Johnson in Berlin about invoice 42.")
            return detector
        slow_jobs.append(("gliner2", make_gliner2))
    if cfg["heavy"] and "privacy-filter" in wanted and pf_candidates and os.path.isfile(gguf):
        def make_pf():
            failures = []
            for candidate in pf_candidates:
                detector = None
                try:
                    detector = PrivacyFilter(candidate, gguf)
                    detector.find("Contact Alice Johnson in Berlin about invoice 42.")
                    return detector
                except Exception as exc:
                    if detector is not None:
                        detector.stop()
                    failures.append("%s: %s" % (os.path.basename(candidate), exc))
                    log("pf-serve candidate failed; trying fallback: %s" % failures[-1])
            raise RuntimeError("no pf-serve candidate could start: %s" % "; ".join(failures))
        slow_jobs.append(("privacy-filter", make_pf))

    targets = finished[0] + len(slow_jobs)

    def load_slow(name, fn):
        first_done.wait()
        if not shutdown.is_set():
            add(name, fn)

    for name, fn in slow_jobs:
        threading.Thread(target=load_slow, args=(name, fn),
                         name="load-%s" % name, daemon=True).start()

    def cleanup():
        shutdown.set()
        first_done.set()
        with lock:
            active = list(detectors)
        for _, detector in active:
            if hasattr(detector, "stop"):
                detector.stop()

    atexit.register(cleanup)

    with lock:
        names = [name for name, _ in detectors]
    if not detectors:
        log("AstrLink is unavailable; no bootstrap detector could be loaded")
        return 1
    sys.stdout.write(json.dumps({
        "device": "cpu",
        "gpu": False,
        "ms": 0,
        "models": names,
        "profile": profile,
    }, ensure_ascii=False) + "\n")
    sys.stdout.flush()

    inp, out = sys.stdin.buffer, sys.stdout.buffer
    disabled = set()
    warm_until = time.perf_counter() + 2.0
    latency_stats = RollingLatencyStats(capacity=512)
    measured_requests = 0

    while True:
        while True:
            with lock:
                have = len(detectors)
            if have >= targets or time.perf_counter() >= warm_until:
                break
            time.sleep(0.05)

        try:
            head = read_optional_exact(inp, 4)
        except EOFError:
            log("truncated request header")
            return 1
        if head is None:
            return 0
        count = struct.unpack("<I", head)[0]
        if count > MAX_REQUEST_TEXTS:
            log("refusing request with %d texts (limit %d)" %
                (count, MAX_REQUEST_TEXTS))
            return 1

        texts = []
        total_bytes = 0
        invalid_utf8 = False
        for _ in range(count):
            try:
                raw_length = read_exact(inp, 4)
                length = struct.unpack("<I", raw_length)[0]
                if length > MAX_TEXT_BYTES or total_bytes + length > MAX_TOTAL_REQUEST_BYTES:
                    log("refusing request that exceeds the text-size limit")
                    return 1
                body = read_exact(inp, length)
            except (EOFError, ValueError):
                return 0
            total_bytes += length
            try:
                texts.append(body.decode("utf-8"))
            except UnicodeDecodeError:
                invalid_utf8 = True
                texts.append("")
        if invalid_utf8:
            message = b"request text is not valid UTF-8"
            out.write(struct.pack("<II", 1, len(message)) + message)
            out.flush()
            continue

        if count == 0:
            out.write(struct.pack("<I", 0))
            out.flush()
            first_done.set()
            continue

        request_started = time.perf_counter()
        try:
            with lock:
                ready = list(detectors)

            pre = {}
            for name, detector in ready:
                if name == "astrlink" and hasattr(detector, "find_many"):
                    result = detector.find_many(texts)
                    if len(result) != len(texts):
                        raise RuntimeError("AstrLink returned an invalid batch size")
                    pre[name] = result

            scale = min(1.0, max(0.15, 10.0 / max(1, len(texts))))
            effective = {name: budget * scale for name, budget in caps.items()}
            spent = {name: 0.0 for name in caps}
            skipped = {name: 0 for name in caps}
            response = bytearray(struct.pack("<I", 0))

            for index, text in enumerate(texts):
                size = len(text.encode("utf-8"))
                per_detector = []
                for name, detector in ready:
                    if name in disabled:
                        continue
                    if name in pre:
                        per_detector.append(pre[name][index])
                        continue
                    if name in ("gliner2", "privacy-filter") and len(texts) > 40:
                        skipped[name] += 1
                        continue
                    if name not in effective:
                        per_detector.append(detector.find(text))
                        continue

                    remaining = effective[name] - spent[name]
                    if remaining <= 0:
                        skipped[name] += 1
                        continue
                    started = time.perf_counter()
                    try:
                        if size > 20000 and name in ("gliner2", "privacy-filter"):
                            found = find_chunked_with_budget(detector, text, remaining, name)
                        else:
                            found = run_with_timeout(
                                lambda detector=detector, text=text: detector.find(text),
                                remaining, name,
                            )
                        per_detector.append(found)
                    except TimeoutError as exc:
                        disabled.add(name)
                        log("%s disabled after timeout: %s" % (name, exc))
                        if hasattr(detector, "stop"):
                            detector.stop()
                    except Exception as exc:
                        disabled.add(name)
                        log("%s disabled after inference error: %s" % (name, exc))
                        if hasattr(detector, "stop"):
                            detector.stop()
                    finally:
                        spent[name] += time.perf_counter() - started

                spans = merge(per_detector)
                spans = [span for span in spans if span["end"] <= size]
                spans = cap_spans_fail_closed(spans, size)
                response += struct.pack("<I", len(spans))
                for span in spans:
                    start, end = span["start"], span["end"]
                    label = span["label"].encode("utf-8")
                    response += struct.pack("<II", start, end)
                    response += struct.pack("<f", float(span["score"]))
                    response += struct.pack("<B", len(label)) + label

            for name, skipped_count in skipped.items():
                if skipped_count:
                    log("request: %s used %.2fs of %.2fs; skipped %d/%d texts" %
                        (name, spent[name], effective[name], skipped_count, len(texts)))
            out.write(response)
            out.flush()
        except Exception as exc:
            log("request failed: %s" % exc)
            message = b"detection failed"
            out.write(struct.pack("<II", 1, len(message)) + message)
            out.flush()
        finally:
            first_done.set()
            latency_stats.add(time.perf_counter() - request_started)
            measured_requests += 1
            if measured_requests % 25 == 0:
                sample = latency_stats.snapshot()
                log("latency: n=%d rolling=%d p50=%.1fms p95=%.1fms p99=%.1fms max=%.1fms" % (
                    measured_requests, sample["samples"], sample["p50_ms"],
                    sample["p95_ms"], sample["p99_ms"], sample["max_ms"],
                ))

if __name__ == "__main__":
    sys.exit(main())
