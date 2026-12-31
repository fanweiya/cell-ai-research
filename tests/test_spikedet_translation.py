import json
import unittest
from collections import Counter
from pathlib import Path

import translation_quality


SAMPLE = json.loads(
    (Path(__file__).parent / "fixtures" / "spikedet_translation.json").read_text(encoding="utf-8")
)


class SpikeDetTranslationTests(unittest.TestCase):
    def test_complete_real_translation_passes(self):
        valid, reason = translation_quality._translation_quality(SAMPLE["source"], SAMPLE["translated"])
        self.assertTrue(valid, reason)
        expected = Counter({"percent:68.3": 1, "percent:51.9": 1, "number:50": 2, "number:95": 1})
        self.assertEqual(translation_quality._numeric_tokens(SAMPLE["source"]), expected)
        self.assertEqual(translation_quality._numeric_tokens(SAMPLE["translated"]), expected)

    def test_metric_spacing_preserves_thresholds(self):
        for metric in ("mAP @ 50", "mAP@ 50", "mAP @50"):
            source = SAMPLE["source"].replace("mAP@50", metric).replace(":95", " : 95")
            with self.subTest(metric=metric):
                valid, reason = translation_quality._translation_quality(source, SAMPLE["translated"])
                self.assertTrue(valid, reason)
                self.assertEqual(
                    translation_quality._numeric_tokens(source),
                    translation_quality._numeric_tokens(SAMPLE["source"]),
                )

    def test_missing_or_changed_threshold_is_rejected(self):
        for original, replacement, token in (
            ("mAP@50 和", "mAP 和", "number:50"),
            ("mAP@50 和", "mAP@55 和", "number:50"),
            ("mAP@50:95", "mAP@50:90", "number:95"),
            ("mAP@50:95", "mAP@50", "number:95"),
        ):
            with self.subTest(original=original, replacement=replacement):
                translated = SAMPLE["translated"].replace(original, replacement, 1)
                self.assertNotEqual(translated, SAMPLE["translated"])
                valid, reason = translation_quality._translation_quality(SAMPLE["source"], translated)
                self.assertFalse(valid)
                self.assertIn(token, reason)

    def test_missing_or_changed_percentage_is_rejected(self):
        for original, replacement, token in (
            ("68.3%", "68.4%", "percent:68.3"),
            ("51.9%", "52.0%", "percent:51.9"),
            ("68.3%", "68.3", "percent:68.3"),
            ("51.9%", "51.9", "percent:51.9"),
            ("51.9%", "", "percent:51.9"),
        ):
            with self.subTest(original=original, replacement=replacement):
                translated = SAMPLE["translated"].replace(original, replacement, 1)
                self.assertNotEqual(translated, SAMPLE["translated"])
                valid, reason = translation_quality._translation_quality(SAMPLE["source"], translated)
                self.assertFalse(valid)
                self.assertIn(token, reason)
