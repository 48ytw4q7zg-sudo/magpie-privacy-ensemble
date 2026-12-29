"""Magpie privacy-model bridge: AstrLink (zh/en) + GLiNER2 + Privacy Filter.

Speaks Magpie's little-endian framing on stdin/stdout. One JSON line (hello)
on stdout after loading, then request/response frames. Nothing else may be
written to stdout; diagnostics go to stderr.

Usage: bridge.py <weights-root>
  <root>/astrlink/{model_int8.onnx, model_int8.onnx_data, tokenizer.json}
  <root>/gliner2/{config.json, model.safetensors, tokenizer.json}
  <root>/pf-serve/pf-serve.exe + <root>/privacy-filter-q8.gguf
"""
import hashlib
import json
import os
import struct
import subprocess
import threading
import sys
import time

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



def log(msg):
    try:
        sys.stderr.write("bridge: %s\n" % msg)
        sys.stderr.flush()
    except Exception:
        pass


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
                    a = text.find(s)
                    if a >= 0:
                        self._add(spans, c2b[a], c2b[a + len(s)], 0.9, kind)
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
    """pf-serve over framed stdio; hello line then u32 frames."""

    def __init__(self, exe, weights):
        self.p = subprocess.Popen(
            [exe, weights], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        line = self.p.stdout.readline()
        hello = json.loads(line.decode("utf-8", "replace"))
        if hello.get("error") or not hello.get("device"):
            raise RuntimeError("pf-serve hello: %s" % hello)
        log("pf-serve on %s in %sms" % (hello["device"], hello.get("ms")))

    def find(self, text):
        body = text.encode("utf-8")
        req = struct.pack("<I", 1) + struct.pack("<I", len(body)) + body
        self.p.stdin.write(req)
        self.p.stdin.flush()
        status = self._u32()
        if status == 1:
            n = self._u32()
            raise RuntimeError("pf-serve error: %s" % self.p.stdout.read(n).decode("utf-8", "replace")[:200])
        n = self._u32()
        spans = []
        for _ in range(n):
            a = self._u32()
            b = self._u32()
            sc = struct.unpack("<f", self.p.stdout.read(4))[0]
            ln = self.p.stdout.read(1)[0]
            label = self.p.stdout.read(ln).decode("utf-8", "replace")
            if label in ALLOWED:
                spans.append({"start": a, "end": b, "score": sc, "label": label})
        return spans

    def _u32(self):
        return struct.unpack("<I", self.p.stdout.read(4))[0]

    def stop(self):
        try:
            self.p.kill()
        except Exception:
            pass


def merge(per_detector):
    """Union spans, drop overlaps: higher score wins, longer on a tie."""
    flat = [s for spans in per_detector for s in spans]
    flat.sort(key=lambda s: (-s["score"], s["start"], -(s["end"] - s["start"])))
    kept = []
    for s in flat:
        if any(s["start"] < k["end"] and k["start"] < s["end"] for k in kept):
            continue
        kept.append(s)
    kept.sort(key=lambda s: s["start"])
    return kept


PROFILES = {
    "daily": ("astrlink",),
    "balanced": ("astrlink", "gliner2"),
    "strict": ("astrlink", "gliner2", "privacy-filter"),
}


# per-request ceilings for the slow detectors, in seconds; Magpie gives a model
# about 15s per request, so the sum stays well under that and the agent's
# latency stays predictable on big requests
CAPS = {"gliner2": 2.0, "privacy-filter": 4.0}


def read_profile(root):
    try:
        data = json.loads(open(os.path.join(root, "profile.json"), encoding="utf-8").read())
        name = str(data.get("profile", "balanced")).lower()
    except Exception:
        data, name = {}, "balanced"
    return (name if name in PROFILES else "balanced"), data


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "weights")
    profile, cfg = read_profile(root)
    caps = dict(CAPS)
    for key, name in (("gliner2Budget", "gliner2"), ("pfBudget", "privacy-filter")):
        try:
            caps[name] = max(0.0, float(cfg.get(key, caps[name])))
        except Exception:
            pass
    wanted = PROFILES[profile]
    detectors = []
    lock = threading.Lock()
    finished = [0]

    def add(name, fn):
        try:
            t0 = time.perf_counter()
            det = fn()
            with lock:
                detectors.append((name, det))
            log("%s loaded in %.1fs" % (name, time.perf_counter() - t0))
        except Exception as e:
            log("%s unavailable: %s" % (name, e))
        finally:
            with lock:
                finished[0] += 1

    ast = os.path.join(root, "astrlink")
    gl = os.path.join(root, "gliner2")
    exe = os.path.join(root, "pf-serve", "pf-serve-vulkan.exe")
    if not os.path.exists(exe):
        exe = os.path.join(root, "pf-serve", "pf-serve.exe")
    gguf = os.path.join(root, "privacy-filter-q8.gguf")

    heavy = bool(cfg.get("heavy", True))
    slow_jobs = []
    if "astrlink" in wanted and os.path.isdir(ast):
        threshold = float(cfg.get("threshold", AstrLink.THRESHOLD))
        add("astrlink", lambda: AstrLink(ast, threshold))
    if heavy and "gliner2" in wanted and os.path.exists(os.path.join(gl, "model.safetensors")):
        def make_gliner2():
            det = Gliner2(gl)
            # The first CUDA call builds kernels and can take ~10 s; do it here
            # so a live request never pays that cost.
            det.find("Contact Alice Johnson in Berlin about invoice 42.")
            return det
        slow_jobs.append(("gliner2", make_gliner2))
    if heavy and "privacy-filter" in wanted and os.path.exists(exe) and os.path.exists(gguf):
        def make_pf():
            det = PrivacyFilter(exe, gguf)
            det.find("Contact Alice Johnson in Berlin about invoice 42.")
            return det
        slow_jobs.append(("privacy-filter", make_pf))
    targets = finished[0] + len(slow_jobs)

    first_done = threading.Event()

    def slow(name, fn):
        # Loading torch/pf-serve costs ~10 s of CPU and would starve the first
        # request, so the heavy detectors only start once it has been answered.
        first_done.wait()
        add(name, fn)

    for name, fn in slow_jobs:
        threading.Thread(target=slow, args=(name, fn), daemon=True).start()
    names = [n for n, _ in detectors]
    sys.stdout.write(json.dumps({"device": "cpu", "gpu": False,
                                 "ms": 0, "models": names,
                                 "profile": profile}) + "\n")
    sys.stdout.flush()
    if not detectors:
        log("no detector loaded")
        return 1

    inp, out = sys.stdin.buffer, sys.stdout.buffer

    def read_exact(n):
        got = b""
        while len(got) < n:
            chunk = inp.read(n - len(got))
            if not chunk:
                return None
            got += chunk
        return got

    # AstrLink is already loaded; the heavy detectors join in the background.
    # Waiting longer than this would push the first request past Magpie's budget.
    warm_until = time.perf_counter() + 2.0

    while True:
        while True:
            with lock:
                have = len(detectors)
            if have >= targets or time.perf_counter() >= warm_until:
                break
            time.sleep(0.05)
        head = read_exact(4)
        if head is None:
            return 0
        count = struct.unpack("<I", head)[0]
        if count > 10000:
            log("refusing a request of %d texts" % count)
            return 1
        texts = []
        for _ in range(count):
            raw = read_exact(4)
            if raw is None:
                return 0
            n = struct.unpack("<I", raw)[0]
            body = read_exact(n)
            if body is None:
                return 0
            texts.append(body.decode("utf-8", "surrogateescape"))
        try:
            ready = list(detectors)
            # Many small texts would otherwise stack up to a full budget each
            # round: shrink the slow detectors' share as the batch grows.
            scale = min(1.0, max(0.15, 10.0 / len(texts)))
            effective = {n: c * scale for n, c in caps.items()}
            spent = {n: 0.0 for n, _ in ready}
            skipped = {n: 0 for n in spent if n in caps}
            pre = {}
            for name, det in ready:
                if hasattr(det, "find_many"):
                    t0 = time.perf_counter()
                    try:
                        pre[name] = det.find_many(texts)
                    finally:
                        spent[name] = spent.get(name, 0.0) + time.perf_counter() - t0
            buf = bytearray(struct.pack("<I", 0))
            for idx, text in enumerate(texts):
                size = len(text.encode("utf-8"))
                per_detector = []
                for name, det in ready:
                    if name in pre:
                        per_detector.append(pre[name][idx])
                        continue
                    if name in ("gliner2", "privacy-filter") and (size > 20000 or len(texts) > 40):
                        continue
                    cap = effective.get(name)
                    if cap is not None and spent.get(name, 0.0) >= cap:
                        skipped[name] += 1
                        continue
                    t0 = time.perf_counter()
                    try:
                        per_detector.append(det.find(text))
                    finally:
                        if name in spent:
                            spent[name] += time.perf_counter() - t0
                spans = [s for s in merge(per_detector)
                         if 0 <= s["start"] < s["end"] <= size]
                buf += struct.pack("<I", len(spans))
                for s in spans:
                    a, b = s["start"], s["end"]
                    buf += struct.pack("<II", a, b)
                    buf += struct.pack("<f", float(s["score"]))
                    lab = s["label"].encode("utf-8")
                    buf += struct.pack("<B", len(lab)) + lab
            for name, n in skipped.items():
                if n:
                    log("request: %s took %.1fs of %.1fs, %d of %d texts left to the others"
                        % (name, spent[name], effective[name], n, len(texts)))
                skipped[name] = 0
        except Exception as e:
            log("request failed: %s" % e)
            msg = b"detection failed"
            buf = struct.pack("<I", 1) + struct.pack("<I", len(msg)) + msg
        out.write(bytes(buf))
        out.flush()
        first_done.set()

if __name__ == "__main__":
    sys.exit(main())
