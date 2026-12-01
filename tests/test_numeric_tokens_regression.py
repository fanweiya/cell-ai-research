import unittest
from collections import Counter

import generate_index


REAL_SOURCE = (
    "Background. Verbalized confidence from a hosted medical vision-language model is usually treated as packaging around an unchanged prediction. "
    "Methods. We held a nine-class colorectal histopathology prompt fixed except for the requested response format and evaluated MedGemma-27b-it on 10,004 validation and 7,180 external-center PathMNIST patches, with preregistered endpoints, randomized ties, and random floors recomputed for each patch set. "
    "Results. Requesting probabilities over all nine classes instead of a ranked top-3 reduced accuracy by 14.8 points on validation, -0.1475 [-0.1594, -0.1353], and 13.4 at the external center, -0.1341 [-0.1484, -0.1196], against chance accuracy of 0.1111. "
    "The nine-class prompt uniquely forbade commentary, reasoning, and a chosen answer; removing that prohibition at matched cardinality and token budget recovered +0.1878 [+0.1623, +0.2134] and +0.1911 [+0.1648, +0.2181], while changing cardinality with the prohibition absent moved accuracy by -0.0013 [-0.0300, +0.0280] and -0.0214 [-0.0494, +0.0071]. "
    "The nine-class format returned no parseable distribution on 7.6 and 7.7 percent of patches, mostly zero vectors in the two least-textured classes, and deferring these failures first explained its measurable selective-prediction gain. "
    "Across four vision-capable models, accuracy did not grade the cost: two models matched on accuracy differed five- to sevenfold. "
    "First-token logit entropy routed better than any elicited signal, +0.1820 [+0.1722, +0.1974] versus +0.0493 [+0.0377, +0.0649] relative to each signal's random floor. "
    "Conclusions. Response format changes a medical vision-language classifier, and the operative component here was the instruction suppressing an answer. "
    "Use logits when available; otherwise request a short ranked list without prohibiting reasoning or a chosen answer."
)

REAL_TRANSLATED = (
    "背景。对于托管部署的医学视觉-语言模型，其以文字表述的置信度通常被视为一层包装，包裹着并未改变的预测结果。"
    "方法。我们固定一个九分类结直肠组织病理学提示词，仅改变所要求的回答格式，并在 10,004 张验证集 PathMNIST 图块和 7,180 张外部中心 PathMNIST 图块上评估 MedGemma-27b-it；采用预注册的终点指标，对并列情况随机化处理，并针对每个图块集重新计算随机基线。"
    "结果。要求输出全部九个类别的概率、而非排序后的前三类（top-3），使验证集准确率下降 14.8 个百分点，为 -0.1475 [-0.1594, -0.1353]；在外部中心下降 13.4 个百分点，为 -0.1341 [-0.1484, -0.1196]；而随机猜测的准确率为 0.1111。"
    "九类别提示词独有之处在于禁止评论、推理以及给出选定答案。在输出类别数与 token 预算相匹配的条件下取消该禁令，准确率回升 +0.1878 [+0.1623, +0.2134] 和 +0.1911 [+0.1648, +0.2181]；而在不存在该禁令的情况下改变输出类别数，准确率变化仅为 -0.0013 [-0.0300, +0.0280] 和 -0.0214 [-0.0494, +0.0071]。"
    "九类别格式在 7.6% 和 7.7% 的图块上未返回可解析的概率分布，这些失败大多是纹理最少的两个类别上的零向量；只有在先对这些失败样本作拒判处理后，才能解释其可测得的选择性预测增益。"
    "在四个具备视觉能力的模型中，准确率并不能区分成本高低：两个准确率相当的模型，成本相差五到七倍。"
    "首 token 的 logit 熵在路由分流上优于任何经提问诱导得到的信号，相对于各信号自身的随机基线分别为 +0.1820 [+0.1722, +0.1974] 与 +0.0493 [+0.0377, +0.0649]。"
    "结论。回答格式会改变医学视觉-语言分类器的表现，本研究中真正起作用的成分是那条抑制给出答案的指令。"
    "在可获取 logits 时应使用 logits；否则应要求模型给出简短的排序列表，且不要禁止推理或给出选定答案。"
)


class NumericTokenRegressionTests(unittest.TestCase):
    def test_percent_spellings_match_symbol(self):
        expected = Counter({"percent:7.6": 1})
        for text in ("7.6 percent", "7.6 per cent", "7.6%", "7.6％"):
            with self.subTest(text=text):
                self.assertEqual(generate_index._numeric_tokens(text), expected)

    def test_shared_percent_unit_marks_and_or_enumerations(self):
        expected = Counter({"percent:7.6": 1, "percent:7.7": 1})
        for text in ("7.6 and 7.7 percent", "7.6 or 7.7 per cent"):
            with self.subTest(text=text):
                self.assertEqual(generate_index._numeric_tokens(text), expected)

    def test_shared_unit_does_not_absorb_independent_number(self):
        self.assertEqual(
            generate_index._numeric_tokens(
                "10 samples and measurements of 7.6 and 7.7 percent"
            ),
            Counter({"number:10": 1, "percent:7.6": 1, "percent:7.7": 1}),
        )

    def test_grouped_and_ungrouped_thousands_match(self):
        grouped = generate_index._numeric_tokens("10,004 validation and 7,180 test patches")
        ungrouped = generate_index._numeric_tokens("10004 validation and 7180 test patches")
        self.assertEqual(grouped, ungrouped)
        self.assertEqual(grouped, Counter({"number:10004": 1, "number:7180": 1}))

    def test_real_probe_translation_passes(self):
        valid, reason = generate_index._translation_quality(REAL_SOURCE, REAL_TRANSLATED)
        self.assertTrue(valid, reason)

    def test_real_probe_missing_value_fails(self):
        translated = REAL_TRANSLATED.replace("在 7.6% 和 7.7% 的图块", "在 7.6% 的图块")
        valid, reason = generate_index._translation_quality(REAL_SOURCE, translated)
        self.assertFalse(valid)
        self.assertIn("percent:7.7", reason)

    def test_real_probe_changed_value_fails(self):
        translated = REAL_TRANSLATED.replace("7.7% 的图块", "7.8% 的图块")
        valid, reason = generate_index._translation_quality(REAL_SOURCE, translated)
        self.assertFalse(valid)
        self.assertIn("percent:7.7", reason)

    def test_shared_percent_unit_omission_fails(self):
        source = "Failures occurred on 7.6 and 7.7 percent of patches."
        translated = "失败分别发生在 7.6 和 7.7 个图块样本中，记录完整。"
        valid, reason = generate_index._translation_quality(source, translated)
        self.assertFalse(valid)
        self.assertIn("percent:7.6", reason)

    def test_multiplier_and_repeated_values_remain_strict(self):
        self.assertEqual(
            generate_index._numeric_tokens("2 million cells and 2 million nuclei"),
            Counter({"number:2000000": 2}),
        )
        source = "2 million cells and 2 million nuclei"
        translated = "共检测 200 万个细胞，并记录了细胞核数量。"
        valid, reason = generate_index._translation_quality(source, translated)
        self.assertFalse(valid)
        self.assertIn("number:2000000", reason)


if __name__ == "__main__":
    unittest.main()
