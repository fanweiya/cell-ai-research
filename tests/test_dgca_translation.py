import json
import unittest
from collections import Counter
from pathlib import Path

import translation_quality


SAMPLE = json.loads(
    (Path(__file__).parent / "fixtures" / "dgca_translation.json").read_text(encoding="utf-8")
)


class DGCAQuantityTranslationTests(unittest.TestCase):
    def test_complete_real_translation_passes(self):
        valid, reason = translation_quality._translation_quality(SAMPLE["source"], SAMPLE["translated"])
        self.assertTrue(valid, reason)
        expected = Counter({"dimension:2": 1, "number:245000": 1})
        self.assertEqual(translation_quality._numeric_tokens(SAMPLE["source"]), expected)
        self.assertEqual(translation_quality._numeric_tokens(SAMPLE["translated"]), expected)

    def test_equivalent_quantity_notations_preserve_value(self):
        for quantity in ("0.245百万", "0.245 百万", "24.5 万", "245000", "245,000", "245 thousand"):
            with self.subTest(quantity=quantity):
                translated = SAMPLE["translated"].replace("0.245 百万", quantity, 1)
                valid, reason = translation_quality._translation_quality(SAMPLE["source"], translated)
                self.assertTrue(valid, reason)

    def test_compound_units_use_the_complete_multiplier(self):
        for unit, expected in (
            ("十万", "24500"), ("百万", "245000"), ("千万", "2450000"),
            ("万", "2450"), ("亿", "24500000"), ("十亿", "245000000"),
            ("百亿", "2450000000"), ("千亿", "24500000000"), ("万亿", "245000000000"),
        ):
            with self.subTest(unit=unit):
                translated = SAMPLE["translated"].replace("0.245 百万", f"0.245 {unit}", 1)
                self.assertEqual(
                    translation_quality._numeric_tokens(translated),
                    Counter({"dimension:2": 1, f"number:{expected}": 1}),
                )

    def test_missing_or_changed_quantity_is_rejected(self):
        for quantity in ("0.245", "0.246 百万", "0.245 万", "0.245 亿", "24.6 万", ""):
            with self.subTest(quantity=quantity):
                translated = SAMPLE["translated"].replace("0.245 百万", quantity, 1)
                valid, reason = translation_quality._translation_quality(SAMPLE["source"], translated)
                self.assertFalse(valid)
                self.assertIn("number:245000", reason)

    def test_changed_dimension_is_rejected(self):
        translated = SAMPLE["translated"].replace("二维", "三维", 1)
        valid, reason = translation_quality._translation_quality(SAMPLE["source"], translated)
        self.assertFalse(valid)
        self.assertIn("dimension:2", reason)
