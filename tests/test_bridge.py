import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

import bridge


class ProtocolHelpersTests(unittest.TestCase):
    def test_diagnostic_logs_redact_emails_credentials_and_user_paths(self):
        stream = io.StringIO()
        original_stderr = bridge.sys.stderr
        bridge.sys.stderr = stream
        try:
            bridge.log(
                "detector failed for private.person@example.test; "
                "Authorization: Bearer syntheticBearerToken123456; "
                "token=synthetic-secret-value; "
                "key=ghp_SYNTHETICPRIVATETOKEN1234567890; "
                "path=/home/alice/private/input.txt; "
                "phone=13800138000; alternate=+1 (415) 555-2671; "
                "remote=192.168.1.24"
            )
        finally:
            bridge.sys.stderr = original_stderr

        output = stream.getvalue()
        for secret in (
            "private.person@example.test",
            "syntheticBearerToken123456",
            "synthetic-secret-value",
            "ghp_SYNTHETICPRIVATETOKEN1234567890",
            "/home/alice",
            "13800138000",
            "+1 (415) 555-2671",
            "192.168.1.24",
        ):
            self.assertNotIn(secret, output)
        self.assertIn("<redacted-email>", output)
        self.assertIn("Bearer <redacted>", output)
        self.assertIn("<redacted-key>", output)
        self.assertIn("<USER_HOME>", output)
        self.assertIn("<redacted-phone>", output)
        self.assertIn("<redacted-ip>", output)

    def test_read_exact_handles_short_reads(self):
        class ShortReader:
            def __init__(self, data):
                self.stream = io.BytesIO(data)

            def read(self, size):
                return self.stream.read(min(size, 2))

        self.assertEqual(bridge.read_exact(ShortReader(b"abcdef"), 6), b"abcdef")

    def test_read_exact_rejects_truncated_frame(self):
        with self.assertRaises(EOFError):
            bridge.read_exact(io.BytesIO(b"ab"), 4)

    def test_read_optional_exact_distinguishes_clean_eof(self):
        self.assertIsNone(bridge.read_optional_exact(io.BytesIO(b""), 4))
        self.assertEqual(bridge.read_optional_exact(io.BytesIO(b"abcd"), 4), b"abcd")

    def test_read_optional_exact_rejects_partial_header(self):
        with self.assertRaises(EOFError):
            bridge.read_optional_exact(io.BytesIO(b"ab"), 4)

    def test_empty_frame_is_supported(self):
        self.assertEqual(bridge.read_exact(io.BytesIO(b""), 0), b"")

    def test_call_with_timeout_returns_result(self):
        self.assertEqual(bridge.run_with_timeout(lambda: 42, 0.5, "unit"), 42)

    def test_call_with_timeout_stops_waiting(self):
        release = threading.Event()
        with self.assertRaises(TimeoutError):
            bridge.run_with_timeout(lambda: release.wait(0.5), 0.02, "unit")
        release.set()

    def test_timed_out_inference_workers_are_bounded_and_recover(self):
        worker_count = bridge.MAX_INFERENCE_WORKERS
        release = threading.Event()
        start = threading.Barrier(worker_count)
        errors = []

        def occupy_slot():
            start.wait(timeout=2)
            try:
                bridge.run_with_timeout(lambda: release.wait(2), 0.1, "blocked")
            except TimeoutError:
                errors.append("timeout")

        callers = [threading.Thread(target=occupy_slot) for _ in range(worker_count)]
        for caller in callers:
            caller.start()
        for caller in callers:
            caller.join(timeout=2)

        self.assertEqual(len(errors), worker_count)
        with self.assertRaisesRegex(TimeoutError, "saturated"):
            bridge.run_with_timeout(lambda: "must not start", 0.02, "overflow")

        release.set()
        self.assertEqual(bridge.run_with_timeout(lambda: "recovered", 1, "recovery"), "recovered")


class OffsetAndMergeTests(unittest.TestCase):
    def test_char_to_byte_maps_multibyte_characters(self):
        self.assertEqual(bridge.char_to_byte("A中🙂"), [0, 1, 4, 8])

    def test_merge_prefers_higher_score_and_removes_overlap(self):
        result = bridge.merge([[
            {"start": 0, "end": 8, "score": 0.8, "label": "private_person"},
            {"start": 2, "end": 5, "score": 0.95, "label": "private_email"},
            {"start": 8, "end": 10, "score": 0.7, "label": "secret"},
        ]])
        self.assertEqual([(x["start"], x["end"]) for x in result], [(2, 5), (8, 10)])

    def test_merge_rejects_invalid_labels_and_scores(self):
        result = bridge.merge([[
            {"start": 0, "end": 2, "score": 0.9, "label": "unknown"},
            {"start": 0, "end": 2, "score": float("nan"), "label": "secret"},
            {"start": -1, "end": 2, "score": 0.9, "label": "secret"},
        ]])
        self.assertEqual(result, [])


class GlinerFallbackSpanTests(unittest.TestCase):
    def test_string_entities_mark_every_occurrence_in_the_text(self):
        class FakeModel:
            def extract_entities(self, text, labels, threshold, include_spans):
                return {"entities": {"email": ["repeat@example.com"]}}

        detector = bridge.Gliner2.__new__(bridge.Gliner2)
        detector.model = FakeModel()
        detector.labels = sorted(bridge.GLINER_LABELS)

        text = "Contact repeat@example.com, then repeat@example.com again."
        spans = detector.find(text)

        self.assertEqual(
            [(span["start"], span["end"], span["label"]) for span in spans],
            [
                (8, 26, "private_email"),
                (33, 51, "private_email"),
            ],
        )


class ProfileTests(unittest.TestCase):
    def test_daily_profile_defaults(self):
        profile, config = bridge.validate_profile({"profile": "daily"})
        self.assertEqual(profile, "daily")
        self.assertEqual(config["threshold"], 0.8)
        self.assertTrue(config["heavy"])

    def test_strict_profile_accepts_explicit_budgets(self):
        profile, config = bridge.validate_profile({
            "profile": "strict",
            "threshold": 0.5,
            "gliner2Budget": 2.5,
            "pfBudget": 5,
            "heavy": True,
        })
        self.assertEqual(profile, "strict")
        self.assertEqual(config["pfBudget"], 5.0)

    def test_unknown_profile_field_is_rejected(self):
        with self.assertRaises(ValueError):
            bridge.validate_profile({"profile": "daily", "thresholdd": 0.8})

    def test_invalid_budget_is_rejected(self):
        with self.assertRaises(ValueError):
            bridge.validate_profile({"profile": "strict", "pfBudget": float("inf")})

    def test_non_boolean_heavy_is_rejected(self):
        with self.assertRaises(ValueError):
            bridge.validate_profile({"profile": "balanced", "heavy": "false"})

    def test_boolean_is_not_accepted_as_a_numeric_threshold_or_budget(self):
        with self.assertRaises(ValueError):
            bridge.validate_profile({"profile": "daily", "threshold": True})
        with self.assertRaises(ValueError):
            bridge.validate_profile({"profile": "strict", "pfBudget": False})


    def test_all_shipped_profile_templates_are_valid(self):
        variants = Path(__file__).resolve().parents[1] / "variants"
        expected = {
            "daily": "daily",
            "safe": "safe",
            "balanced": "balanced",
            "strict": "strict",
        }
        for folder, profile_name in expected.items():
            with self.subTest(folder=folder):
                profile, _ = bridge.read_profile(str(variants / folder))
                self.assertEqual(profile, profile_name)

    def test_read_profile_reads_file(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "profile.json").write_text(
                json.dumps({"profile": "daily"}), encoding="utf-8"
            )
            profile, config = bridge.read_profile(directory)
            self.assertEqual(profile, "daily")
            self.assertEqual(config["threshold"], 0.8)



    def test_long_entity_over_512_characters_crossing_default_window_is_detected(self):
        secret = "S" * 700
        prefix = ("前" * 10) + ("x" * (7900 - 10))
        text = prefix + secret + ("y" * 300)

        class LongBoundaryDetector:
            def find(self, chunk):
                start = chunk.find(secret)
                if start < 0:
                    return []
                c2b = bridge.char_to_byte(chunk)
                return [{
                    "start": c2b[start],
                    "end": c2b[start + len(secret)],
                    "score": 0.99,
                    "label": "secret",
                }]

        spans = bridge.find_chunked_with_budget(
            LongBoundaryDetector(), text, 2.0, "long-boundary",
        )
        expected_start = len(prefix.encode("utf-8"))
        expected_end = expected_start + len(secret.encode("utf-8"))
        self.assertEqual(
            [(span["start"], span["end"], span["label"]) for span in spans],
            [(expected_start, expected_end, "secret")],
        )
        self.assertEqual(
            text.encode("utf-8")[spans[0]["start"]:spans[0]["end"]].decode("utf-8"),
            secret,
        )

    def test_quoted_multiword_credentials_are_redacted_as_a_whole_value(self):
        message = (
            'password="correct horse battery staple"; '
            "passphrase='multi word private phrase'; "
            'api_key="key material with embedded spaces"; '
            'token="bearer token value across words"'
        )
        output = bridge.redact_log_message(message)
        for secret in (
            "correct horse battery staple",
            "multi word private phrase",
            "key material with embedded spaces",
            "bearer token value across words",
        ):
            self.assertNotIn(secret, output)
        self.assertEqual(output.count("<redacted>"), 4)


if __name__ == "__main__":
    unittest.main()


class StreamingRedactionAndLatencyTests(unittest.TestCase):
    def test_chunked_detector_preserves_utf8_offsets_and_boundary_entities(self):
        secret = "secret@example.com"
        text = "前" * 18 + secret + "尾" * 20

        class FakeDetector:
            def find(self, chunk):
                start = chunk.find(secret)
                if start < 0:
                    return []
                c2b = bridge.char_to_byte(chunk)
                return [{
                    "start": c2b[start],
                    "end": c2b[start + len(secret)],
                    "score": 0.99,
                    "label": "private_email",
                }]

        spans = bridge.find_chunked_with_budget(
            FakeDetector(), text, 1.0, "fake", window_chars=24, overlap_chars=10,
        )
        expected_start = len(("前" * 18).encode("utf-8"))
        expected_end = expected_start + len(secret.encode("utf-8"))
        self.assertEqual(
            [(span["start"], span["end"], span["label"]) for span in spans],
            [(expected_start, expected_end, "private_email")],
        )
        self.assertEqual(text.encode("utf-8")[spans[0]["start"]:spans[0]["end"]].decode(), secret)

    def test_chunked_detector_rejects_invalid_window_settings(self):
        with self.assertRaises(ValueError):
            bridge.find_chunked_with_budget(object(), "text", 1.0, "fake", window_chars=10, overlap_chars=10)

    def test_chunked_detector_rejects_invalid_long_document_budgets(self):
        class NeverCalled:
            def find(self, _chunk):
                raise AssertionError("invalid budgets must be rejected before inference")

        detector = NeverCalled()
        long_text = "x" * 30
        for invalid in (True, False, 0, -1, float("nan"), float("inf"), "1"):
            with self.subTest(budget=invalid):
                with self.assertRaises(TimeoutError):
                    bridge.find_chunked_with_budget(
                        detector, long_text, invalid, "fake",
                        window_chars=10, overlap_chars=2,
                    )

    def test_chunked_detector_rejects_boolean_window_sizes(self):
        with self.assertRaises(ValueError):
            bridge.find_chunked_with_budget(
                object(), "long enough", 1.0, "fake",
                window_chars=True, overlap_chars=0,
            )

    def test_rolling_latency_stats_reports_p95_p99_and_bounds_memory(self):
        stats = bridge.RollingLatencyStats(capacity=4)
        for value in (0.1, 0.2, 0.3, 0.4, 0.5):
            stats.add(value)
        snapshot = stats.snapshot()
        self.assertEqual(snapshot["samples"], 4)
        self.assertEqual(snapshot["p50_ms"], 350.0)
        self.assertEqual(snapshot["p95_ms"], 485.0)
        self.assertEqual(snapshot["p99_ms"], 497.0)
        self.assertEqual(snapshot["max_ms"], 500.0)

    def test_rolling_latency_stats_ignores_nonfinite_and_negative_values(self):
        stats = bridge.RollingLatencyStats()
        for value in (float("nan"), float("inf"), -1):
            stats.add(value)
        self.assertEqual(stats.snapshot()["samples"], 0)


class RedactionRegressionTests(unittest.TestCase):
    def test_url_and_html_encoded_private_values_are_redacted(self):
        message = (
            "email=private.person%40example.test "
            "token%3Dsk-syntheticEncodedSecret98765 "
            "contact=alice&#64;example.test "
            "home=%2Fhome%2Falice%2Fprivate.txt"
        )
        output = bridge.redact_log_message(message)
        for secret in (
            "private.person@example.test",
            "sk-syntheticEncodedSecret98765",
            "alice@example.test",
            "/home/alice",
            "private.txt",
        ):
            self.assertNotIn(secret, output)
        self.assertIn("<redacted-email>", output)
        self.assertIn("token=<redacted>", output)
        self.assertIn("<USER_HOME>", output)

    def test_natural_language_with_sensitive_words_is_not_redacted(self):
        prose = (
            "Bearer authentication is enabled; the secret sauce and token budget "
            "are documented in the API key rotation guide."
        )
        self.assertEqual(bridge.redact_log_message(prose), prose)

    def test_encoded_non_sensitive_text_is_decoded_but_not_misclassified(self):
        prose = "status=ready; path=%2Fdocs%2Fguide; version=1.2.3"
        self.assertEqual(
            bridge.redact_log_message(prose),
            "status=ready; path=/docs/guide; version=1.2.3",
        )

    def test_chunk_timeout_redacts_unscanned_tail_and_entity_crossing_boundary(self):
        class TimingOutDetector:
            def __init__(self):
                self.calls = 0

            def find(self, _chunk):
                self.calls += 1
                if self.calls == 1:
                    return [
                        {"start": 100, "end": 120, "score": 0.99, "label": "private_email"},
                        # This entity begins before the next window and ends inside it.
                        {"start": 500, "end": 520, "score": 0.99, "label": "private_phone"},
                    ]
                raise TimeoutError("synthetic later-window timeout")

        text = "x" * 2048
        detector = TimingOutDetector()
        spans = bridge.find_chunked_with_budget(
            detector, text, 5.0, "timeout-fixture",
            window_chars=1024, overlap_chars=512,
        )

        self.assertEqual(
            spans,
            [
                {"start": 100, "end": 120, "score": 0.99, "label": "private_email"},
                {"start": 500, "end": len(text.encode("utf-8")),
                 "score": 1.0, "label": "secret"},
            ],
        )
        self.assertEqual(detector.calls, 2)

    def test_sensitive_entity_crossing_chunk_boundary_keeps_utf8_byte_offsets(self):
        secret = "repeat@example.com"
        prefix = "隐私信息："
        text = prefix + ("x" * 21) + secret + ("y" * 30)
        window_chars = len(prefix) + 24
        overlap_chars = len(secret) + 4

        class BoundaryDetector:
            def find(self, chunk):
                pos = chunk.find(secret)
                if pos < 0:
                    return []
                offsets = bridge.char_to_byte(chunk)
                return [{
                    "start": offsets[pos],
                    "end": offsets[pos + len(secret)],
                    "score": 0.99,
                    "label": "private_email",
                }]

        spans = bridge.find_chunked_with_budget(
            BoundaryDetector(), text, 1.0, "boundary",
            window_chars=window_chars, overlap_chars=overlap_chars,
        )
        expected_start = len((prefix + ("x" * 21)).encode("utf-8"))
        expected_end = expected_start + len(secret.encode("utf-8"))
        self.assertEqual(
            [(span["start"], span["end"]) for span in spans],
            [(expected_start, expected_end)],
        )
        self.assertEqual(
            text.encode("utf-8")[expected_start:expected_end].decode("utf-8"),
            secret,
        )



class SpanLimitSafetyTests(unittest.TestCase):
    def test_overflow_keeps_precise_prefix_and_redacts_the_entire_remaining_tail(self):
        text_bytes = 3000
        spans = [
            {
                "start": index * 3,
                "end": index * 3 + 1,
                "score": 0.99,
                "label": "private_email",
            }
            for index in range(513)
        ]

        capped = bridge.cap_spans_fail_closed(spans, text_bytes)

        self.assertEqual(len(capped), bridge.MAX_SPANS_PER_TEXT)
        self.assertEqual(capped[:511], spans[:511])
        self.assertEqual(
            capped[-1],
            {
                "start": spans[511]["start"],
                "end": text_bytes,
                "score": 1.0,
                "label": "secret",
            },
        )
        # Every original span after the precise prefix is contained in the
        # conservative tail redaction; no overflow entity can remain exposed.
        for original in spans[511:]:
            self.assertLessEqual(capped[-1]["start"], original["start"])
            self.assertGreaterEqual(capped[-1]["end"], original["end"])

    def test_exact_span_limit_does_not_trigger_conservative_tail_redaction(self):
        spans = [
            {
                "start": index * 2,
                "end": index * 2 + 1,
                "score": 0.95,
                "label": "private_phone",
            }
            for index in range(bridge.MAX_SPANS_PER_TEXT)
        ]

        capped = bridge.cap_spans_fail_closed(spans, 2048)

        self.assertEqual(capped, spans)
        self.assertNotEqual(capped[-1]["label"], "secret")

    def test_overflow_with_invalid_tail_offset_fails_closed_instead_of_dropping_spans(self):
        spans = [
            {
                "start": index,
                "end": index + 1,
                "score": 0.9,
                "label": "secret",
            }
            for index in range(513)
        ]

        with self.assertRaisesRegex(ValueError, "cannot be represented safely"):
            bridge.cap_spans_fail_closed(spans, 0)
