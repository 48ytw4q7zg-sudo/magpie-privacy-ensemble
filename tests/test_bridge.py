import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

import bridge


class ProtocolHelpersTests(unittest.TestCase):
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

    def test_astrlink_batch_returns_one_result_per_text(self):
        class FakeAstrLink:
            def find_many(self, texts):
                return [[] for _ in texts]

        self.assertEqual(bridge.run_astrlink_batch(FakeAstrLink(), ["one", "two"]), [[], []])

    def test_astrlink_batch_rejects_a_short_result(self):
        class FakeAstrLink:
            def find_many(self, texts):
                return [[]]

        with self.assertRaisesRegex(RuntimeError, "invalid batch result"):
            bridge.run_astrlink_batch(FakeAstrLink(), ["one", "two"])

    def test_astrlink_batch_timeout_is_bounded_and_propagated(self):
        release = threading.Event()

        class BlockingAstrLink:
            def find_many(self, texts):
                release.wait(2)
                return [[] for _ in texts]

        try:
            with self.assertRaises(TimeoutError):
                bridge.run_astrlink_batch(BlockingAstrLink(), ["sensitive"], timeout=0.02)
        finally:
            release.set()

    def test_astrlink_batch_budget_has_a_floor_and_hard_ceiling(self):
        self.assertEqual(bridge.astrlink_batch_budget(["short"]), 5.0)
        large = "x" * (4 * 1024 * 1024)
        self.assertEqual(bridge.astrlink_batch_budget([large]), 30.0)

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


if __name__ == "__main__":
    unittest.main()
