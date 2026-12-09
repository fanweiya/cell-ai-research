import unittest
from collections import Counter

import generate_index


# 2026-12-09 从 papers.json 的 2612.11327v1 条目读取，原样保留作为真实回归样本。
WOOD_MICROSCOPY_SOURCE = (
    "Identifying species directly from timber helps verify species declarations in international trade and supports legitimate trade. "
    "Yet no dedicated foundation model has been publicly available for light micrographs of wood. "
    "Using Masked Siamese Networks (MSN) on approximately 100,000 micrographs, we pretrained a Vision Transformer (ViT-S/16) from scratch (MSN-W) and continued pretraining its ImageNet-pretrained counterpart (MSN-G) to obtain MSN-GW. "
    "With all encoders frozen, we compared representations from both models, five general-purpose ViT-S/16 vision foundation models (MoCo v3, MAE, iBOT, MSN-G, DINOv3), and larger encoders (ViT-B/16, ViT-L/16). "
    "On XDD_015 (Kyoto University's Xylarium Digital Database), Extreme Low-Shot linear probing used one transverse micrograph per reference tree to classify micrographs from held-out trees of the same taxa. "
    "With one reference tree per taxon (73 species-level taxa), MSN-GW achieved 42.26% Top-1 and 84.88% Top-5 Balanced Accuracy. "
    "Across sizes, MSN-G ViT-L/16 led general-purpose encoders on both metrics (39.92%, 77.14%). "
    "At each shot count (1, 2, 5), MSN-GW led all 20 encoder variants in mean Top-5 Balanced Accuracy. "
    "We designed a cross-magnification specimen retrieval task for ArchiWood's Anatomy collection (one correct match among 110 candidate specimens). "
    "Six ordered query-gallery magnification pairs (40x, 100x, 200x) per plane (transverse, radial, tangential) yielded 18 equally weighted configurations. "
    "MSN-W led all encoders (30.54% Top-1 Accuracy, 54.95% Top-5 Accuracy), exceeding the best general-purpose scores by 14.63 and 20.51 percentage points, respectively. "
    "These results suggest wood-specific pretraining benefits both downstream tasks. "
    "On Hugging Face, we release the first publicly available weights for vision backbones pretrained on light micrographs of wood via self-supervised learning. "
    "https://huggingface.co/mantis-ryuji/woodmicrossl"
)


# 2026-12-09 由项目现有翻译接口返回，原样保留作为真实回归样本。
WOOD_MICROSCOPY_TRANSLATED = (
    "直接从木材中鉴定树种，有助于核实国际贸易中的物种申报，从而支持合规贸易。然而，目前尚无专门针对木材光学显微图像的基础模型公开发布。"
    "本研究采用 Masked Siamese Networks（MSN），在约 100,000 张显微图像上从头预训练了一个 Vision Transformer（ViT-S/16），记为 MSN-W；同时对其 ImageNet 预训练版本进行持续预训练，得到 MSN-GW。"
    "在所有编码器参数冻结的条件下，我们对上述两个模型、五个通用 ViT-S/16 视觉基础模型（MoCo v3、MAE、iBOT、MSN-G、DINOv3）以及更大规模的编码器（ViT-B/16、ViT-L/16）的表征性能进行了比较。"
    "在 XDD_015 数据集（京都大学木材标本馆数字数据库）上，极少样本线性探针实验（Extreme Low-Shot linear probing）以每棵参考树一张横截面显微图像为条件，对来自相同分类单元中保留树木的显微图像进行分类。"
    "在每个分类单元仅一棵参考树的设置下（共 73 个种级分类单元），MSN-GW 实现了 42.26% 的 Top-1 均衡准确率和 84.88% 的 Top-5 均衡准确率。"
    "在各规模编码器中，MSN-G ViT-L/16 在两项指标上均领先于通用编码器（39.92%、77.14%）。"
    "在每个样本数量（1、2、5）下，MSN-GW 在全部 20 种编码器变体的平均 Top-5 均衡准确率中均排名第一。"
    "此外，我们针对 ArchiWood 解剖学图像集设计了一项跨放大倍数标本检索任务（110 个候选标本中含一个正确匹配）。"
    "按切面（横切、径切、弦切）分类，每个切面包含六对有序的查询-图库放大倍数组合（40×、100×、200×），共产生 18 个等权重配置。"
    "MSN-W 在所有编码器中表现最优，Top-1 准确率为 30.54%，Top-5 准确率为 54.95%，分别比最佳通用编码器高出 14.63 和 20.51 个百分点。"
    "上述结果表明，针对木材的专项预训练对两项下游任务均有裨益。我们已在 Hugging Face 上发布了首批公开可用的权重，这些权重来自以自监督学习方式在木材光学显微图像上预训练的视觉骨干网络。"
    "https://huggingface.co/mantis-ryuji/woodmicrossl"
)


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


class WoodMicroscopyTranslationRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WOOD_MICROSCOPY_SOURCE

    def test_top_rank_identifier_is_not_shared_percentage(self):
        source_excerpt = "42.26% Top-1 and 84.88% Top-5 Balanced Accuracy"
        self.assertEqual(
            generate_index._numeric_tokens(source_excerpt),
            Counter({
                "percent:42.26": 1,
                "number:1": 1,
                "percent:84.88": 1,
                "number:5": 1,
            }),
        )

    def test_real_interface_translation_passes(self):
        valid, reason = generate_index._translation_quality(
            self.source, WOOD_MICROSCOPY_TRANSLATED
        )
        self.assertTrue(valid, reason)

    def test_real_interface_translation_missing_number_fails(self):
        translated = WOOD_MICROSCOPY_TRANSLATED.replace(
            "110 个候选标本", "候选标本"
        )
        valid, reason = generate_index._translation_quality(self.source, translated)
        self.assertFalse(valid)
        self.assertIn("number:110", reason)

    def test_real_interface_translation_changed_number_fails(self):
        translated = WOOD_MICROSCOPY_TRANSLATED.replace(
            "73 个种级分类单元", "74 个种级分类单元"
        )
        valid, reason = generate_index._translation_quality(self.source, translated)
        self.assertFalse(valid)
        self.assertIn("number:73", reason)

    def test_real_interface_translation_missing_percent_unit_fails(self):
        translated = WOOD_MICROSCOPY_TRANSLATED.replace(
            "42.26% 的 Top-1", "42.26 的 Top-1"
        )
        valid, reason = generate_index._translation_quality(self.source, translated)
        self.assertFalse(valid)
        self.assertIn("percent:42.26", reason)


if __name__ == "__main__":
    unittest.main()
