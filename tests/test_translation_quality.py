from __future__ import annotations

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import generate_index
import translation_quality

PROJECT = Path(__file__).resolve().parents[1]


class NumericTokenTests(unittest.TestCase):
    def test_percent_range_marks_both_ends(self):
        source = "region-based methods retained ~60 to ~80% of faithfulness"
        self.assertEqual(
            translation_quality._numeric_tokens(source),
            Counter({"percent_range:60": 1, "percent_range:80": 1}),
        )

    def test_percent_range_does_not_absorb_bare_number(self):
        # 源文同时含 "60 to 80%" 与裸数字 "60 GPUs"：
        # 范围端点记为 percent_range，裸 60 必须保持 number 语义。
        source = "trained on 60 GPUs, accuracy rose 60 to 80%"
        self.assertEqual(
            translation_quality._numeric_tokens(source),
            Counter({"number:60": 1, "percent_range:60": 1, "percent_range:80": 1}),
        )

    def test_translated_percent_range_matches_source_range(self):
        source = "accuracy rose 60 to 80% on 60 GPUs"
        translated = "在 60 块 GPU 上，准确率从 60% 到 80% 不等"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertTrue(valid, reason)

    def test_percent_symbol_glued_to_following_word(self):
        source = "a melanoma AUC of 97.84%on PH2, and a DSC of 88.92% on ISIC 2018"
        self.assertEqual(
            translation_quality._numeric_tokens(source),
            Counter({"percent:97.84": 1, "percent:88.92": 1, "number:2018": 1}),
        )

    def test_bare_numbers_stay_bare(self):
        self.assertEqual(
            translation_quality._numeric_tokens("Six species and 60 pollen grains"),
            Counter({"number:60": 1}),
        )

    def test_metric_names_are_not_unit_multipliers(self):
        source = "0.6890 mAP50-95 and 0.9687 macro-F1"
        self.assertEqual(
            translation_quality._numeric_tokens(source),
            Counter({"number:0.689": 1, "number:95": 1, "number:0.9687": 1}),
        )

    def test_repeated_value_keeps_multiplicity(self):
        # 回归 #405：同一数值既作范围端点又独立出现时，计数必须保留。
        source = "accuracy rose from 60% to 80%, with 60% dropout in training"
        self.assertEqual(
            translation_quality._numeric_tokens(source),
            Counter({"percent_range:60": 1, "percent_range:80": 1, "percent:60": 1}),
        )


class TranslationQualityTests(unittest.TestCase):
    def test_percent_range_translation_passes(self):
        source = "retained ~60 to ~80% of faithfulness"
        translated = "基于区域的方法在全息成像下保留了约 60%～80% 的忠实性"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertTrue(valid, reason)

    def test_percent_attached_to_metric_passes(self):
        source = "a melanoma AUC of 97.84%on PH2"
        translated = "在 PH2 上取得了 97.84% 的黑色素瘤 AUC，泛化表现稳定"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertTrue(valid, reason)

    def test_missing_number_still_fails(self):
        source = "a DSC of 88.92% on the test set"
        translated = "在测试集上取得了 89.92% 的 DSC，指标略高"
        valid, _ = translation_quality._translation_quality(source, translated)
        self.assertFalse(valid)

    def test_dropped_percent_still_fails(self):
        source = "retained 80% of faithfulness"
        translated = "在整体实验中保留了 80 的忠实性指标"
        valid, _ = translation_quality._translation_quality(source, translated)
        self.assertFalse(valid)

    def test_percent_range_verb_breaks_range_still_passes(self):
        # 回归 #5：源文 "from 60% to 80%" 译作 "从 60% 提升到 80%"，
        # "提升到" 隔断范围写法，译文只产出 percent:60/80，
        # 与源文 percent_range:60/80 按数值等价，不应判遗漏数字。
        source = "accuracy improved from 60% to 80% with the new method"
        translated = "新方法将准确率从 60% 提升到 80%，效果显著提升"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertTrue(valid, reason)

    def test_empty_source_is_rejected(self):
        valid, reason = translation_quality._translation_quality(
            "", "输入内容为空。请提供需要翻译的英文摘要文本。"
        )
        self.assertFalse(valid)
        self.assertIn("原文为空", reason)

    def test_dropped_independent_percent_fails(self):
        # 回归 #405：源文 60% 出现两次（范围端点 + 独立 dropout），
        # 译文只保留一次时必须判遗漏。
        source = "accuracy rose from 60% to 80%, with 60% dropout in training"
        translated = "新方法将准确率从 60% 提升到 80%，训练效果显著"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertFalse(valid, reason)
        self.assertIn("percent:60", reason)

    def test_all_percents_kept_passes(self):
        source = "accuracy rose from 60% to 80%, with 60% dropout in training"
        translated = "准确率从 60% 提升到 80%，训练时 dropout 为 60%，效果显著"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertTrue(valid, reason)


class ProviderErrorTextTests(unittest.TestCase):
    QUOTA_TEXT = (
        "近 7 天免费额度已用完，预计11月28日 08:31 恢复。开通订阅畅享更多额度。\n\n"
        "[开通豆包订阅](https://www.doubao.com/member/subscription"
        "?com_quota_cost_fk_id=1153121480141652732&custom_tracing_extra=%7B%7D)"
    )

    def test_quota_text_is_provider_error(self):
        self.assertTrue(translation_quality.looks_like_provider_error(self.QUOTA_TEXT))

    def test_english_quota_text_is_provider_error(self):
        self.assertTrue(translation_quality.looks_like_provider_error(
            "Quota exceeded. Please upgrade your plan or try again later."))

    def test_project_url_is_not_provider_error(self):
        # 回归：正常译文常带项目链接（GitHub/HuggingFace），不得误判。
        text = "我们开源了代码，详见 https://github.com/example/repo，实验效果显著提升"
        self.assertFalse(translation_quality.looks_like_provider_error(text))

    def test_legit_titles_with_weak_markers_are_not_provider_error(self):
        # 回归 #631：弱标记（产品名/通用词）单独出现是合法译文，
        # 裸子串匹配曾把这类标题误判为供应商错误文本并清空。
        for text in (
            "基于豆包大模型的细胞图像分割与计数方法",
            "基于豆包（Doubao）大模型的细胞图像分割与计数方法",
            "面向会员制众包标注平台的细胞图像标注质量控制方法",
            "基于采样 quota 的空间转录组细胞类型注释方法",
        ):
            self.assertFalse(translation_quality.looks_like_provider_error(text), text)

    def test_legit_url_with_pay_path_is_not_provider_error(self):
        # 回归 #631：项目链接路径含 /pay 不得单独触发误判。
        text = "我们开源了代码与计费演示，详见 https://github.com/example/pay-tool 仓库"
        self.assertFalse(translation_quality.looks_like_provider_error(text))

    def test_multiple_weak_marker_groups_are_provider_error(self):
        # 两个不同弱标记概念组同时命中仍是供应商话术，须判定。
        self.assertTrue(translation_quality.looks_like_provider_error(
            "Your quota is insufficient, please check your subscription status."))

    def test_load_translations_keeps_legit_titles(self):
        # 回归 #631：合法标题经缓存清洗后必须原样保留，不得静默清空。
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text(json.dumps({
                "2611.25525v1": {
                    "title_zh": "基于豆包大模型的细胞图像分割与计数方法",
                    "abstract_zh": "面向会员制众包标注平台的细胞图像标注质量控制方法研究。",
                    "translation_version": 2,
                },
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(generate_index, "TRANSLATIONS_CACHE", cache):
                data = generate_index._load_translations()
        self.assertEqual(data["2611.25525v1"]["title_zh"], "基于豆包大模型的细胞图像分割与计数方法")
        self.assertTrue(data["2611.25525v1"]["abstract_zh"].startswith("面向会员制"))

    def test_quota_text_fails_quality_gate(self):
        # 回归 #399/#403：额度耗尽提示有足量中文，旧门直接放行。
        source = "We propose a new method for cryo-EM reconstruction from noisy images."
        valid, reason = translation_quality._translation_quality(source, self.QUOTA_TEXT)
        self.assertFalse(valid)
        self.assertIn("供应商错误提示", reason)

    def test_load_translations_clears_provider_error(self):
        # 回归 #403：缓存读取侧不得裸信，错误文本读入即清空待重译。
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text(json.dumps({
                "2611.25525v1": {
                    "title_zh": "基于去噪图像矩的从头 cryo-EM 重建",
                    "abstract_zh": self.QUOTA_TEXT,
                    "translation_version": 2,
                },
                "2611.23765v1": {
                    "title_zh": "正常标题翻译内容测试",
                    "abstract_zh": "这是一段正常的中文摘要翻译内容，用于测试缓存加载逻辑是否正常工作。",
                    "translation_version": 2,
                },
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(generate_index, "TRANSLATIONS_CACHE", cache):
                data = generate_index._load_translations()
        self.assertEqual(data["2611.25525v1"]["abstract_zh"], "")
        self.assertEqual(data["2611.25525v1"]["title_zh"], "基于去噪图像矩的从头 cryo-EM 重建")
        self.assertTrue(data["2611.23765v1"]["abstract_zh"].startswith("这是一段正常"))

    def test_non_string_fields_do_not_crash(self):
        # DSH 复核发现：缓存字段为非字符串时旧判定会崩溃。
        self.assertFalse(translation_quality.looks_like_provider_error(123))
        self.assertFalse(translation_quality.looks_like_provider_error(None))
        self.assertFalse(translation_quality.is_usable_translation(["不是字符串"]))
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text(json.dumps({
                "2601.00001": {"title_zh": 123, "abstract_zh": ["x"], "translation_version": 2},
            }), encoding="utf-8")
            with patch.object(generate_index, "TRANSLATIONS_CACHE", cache):
                data = generate_index._load_translations()
        self.assertEqual(data["2601.00001"]["title_zh"], 123)

    def test_load_translations_clears_bad_key_points(self):
        # DSH 复核发现：key_points_zh 也要纳入缓存清理，否则脏要点永久缓存。
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text(json.dumps({
                "2611.25525v1": {
                    "title_zh": "正常标题翻译内容测试",
                    "abstract_zh": "这是一段正常的中文摘要翻译内容，用于测试缓存加载逻辑是否正常工作。",
                    "key_points_zh": self.QUOTA_TEXT,
                    "translation_version": 2,
                },
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(generate_index, "TRANSLATIONS_CACHE", cache):
                data = generate_index._load_translations()
        self.assertEqual(data["2611.25525v1"]["key_points_zh"], "")
        self.assertTrue(data["2611.25525v1"]["abstract_zh"].startswith("这是一段正常"))

    def test_legit_multiple_urls_each_with_one_weak_marker_are_not_provider_error(self):
        # 回归 #631 N1：URL 弱标记须按概念组计数、跨 URL 只计组不计次数；
        # 旧实现按「每 URL × 每标记」累加出现次数，两个合法链接各含一个
        # 同组弱标记（合计出现 2 次）即被判报错页。
        for text in (
            "代码与演示见 https://a.com/pay-x 与 https://b.com/pay-y 两个页面",
            "代码见 https://github.com/doubao-lab/a 与 https://github.com/x/doubao-b 两个仓库",
        ):
            self.assertFalse(translation_quality.looks_like_provider_error(text), text)

    def test_legit_single_url_with_two_weak_markers_same_group_is_not_provider_error(self):
        # 回归 #631 N1：单个 URL 同时含 /pay 与 /pricing 属同一概念组，只算一组。
        text = "工具的付费说明见 https://example.com/pay/pricing 页面，代码开源免费使用"
        self.assertFalse(translation_quality.looks_like_provider_error(text))

    def test_urls_with_weak_markers_from_two_groups_are_provider_error(self):
        # 两个不同 URL 弱概念组（产品域名 + 付费路径）同时命中仍须判定，
        # 防止把 URL 弱标记整体删掉或改成永不触发也全绿。
        text = "详情见 https://www.doubao.com/chat 与 https://example.com/pay 页面"
        self.assertTrue(translation_quality.looks_like_provider_error(text))

    def test_body_weak_word_plus_doubao_url_is_not_provider_error(self):
        # 回归（DSH 二轮复核新发现）：正文弱计数曾把 URL 子串算进正文池——
        # 正文一个弱词（quota/会员）加上 GitHub 链接里的 doubao 子串就凑满
        # 两个弱组误判。正文池与 URL 池隔离后不得再判。
        for text in (
            "基于 quota 的细胞分割方法，代码见 https://github.com/doubao-lab/x",
            "面向会员制平台的研究，代码见 https://github.com/doubao-lab/x",
        ):
            self.assertFalse(translation_quality.looks_like_provider_error(text), text)

    def test_body_weak_word_plus_plain_url_is_not_provider_error(self):
        # 对照：正文弱词 + 普通项目链接同样不得判。
        for text in (
            "基于 quota 的细胞分割方法，代码见 https://github.com/example/cellseg",
            "面向会员制平台的研究，代码见 https://github.com/example/platform",
        ):
            self.assertFalse(translation_quality.looks_like_provider_error(text), text)

    def test_body_two_weak_groups_with_legit_url_still_provider_error(self):
        # 对照：正文本身已有两个弱组时，剥 URL 不得把真报错文案放过去。
        text = "您的 quota 已不足，subscription 已过期，详情见 https://github.com/example/repo"
        self.assertTrue(translation_quality.looks_like_provider_error(text))

    def test_load_translations_keeps_body_weak_word_with_doubao_url(self):
        # 回归（DSH 二轮复核新发现）：上述形态经缓存清洗必须原样保留，
        # 不得被静默清空（validate 侧同函数，结论一致）。
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text(json.dumps({
                "2611.25525v1": {
                    "title_zh": "基于 quota 的细胞分割方法研究",
                    "abstract_zh": "基于 quota 的细胞分割方法，代码见 https://github.com/doubao-lab/x，实验效果显著。",
                    "translation_version": 2,
                },
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(generate_index, "TRANSLATIONS_CACHE", cache):
                data = generate_index._load_translations()
        self.assertIn("doubao-lab", data["2611.25525v1"]["abstract_zh"])
        self.assertEqual(data["2611.25525v1"]["title_zh"], "基于 quota 的细胞分割方法研究")

    def test_error_text_glued_after_url_without_space_is_provider_error(self):
        # 回归（DSH r3 新发现）：URL 正则曾用 \S+，会把 URL 后无空白紧跟的
        # 中文正文一并吞进 URL 匹配，正文池剥离后报错话术被删掉而漏判。
        for text in (
            "详见 https://github.com/example/x，您的额度已用完，请充值",
            "代码见 https://github.com/example/x，会员制quota不足",
        ):
            self.assertTrue(translation_quality.looks_like_provider_error(text), text)

    def test_chinese_text_glued_after_url_is_not_provider_error(self):
        # 对照：URL 后无空白紧跟的正常中文正文不得误判（正文回到正文池后
        # 本就无标记，不能因收紧 URL 正则反而凑出命中）。
        for text in (
            "我们开源了代码，详见 https://github.com/example/repo，实验效果显著提升",
            "详见 https://github.com/example/x，本文方法在三个数据集上均取得最佳效果",
        ):
            self.assertFalse(translation_quality.looks_like_provider_error(text), text)

    def test_load_translations_clears_error_text_glued_after_url(self):
        # 回归（DSH r3）：上述漏判形态经缓存清洗必须被清空待重译，
        # validate 侧同函数，结论一致。
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text(json.dumps({
                "2611.25525v1": {
                    "title_zh": "基于去噪图像矩的从头 cryo-EM 重建",
                    "abstract_zh": "详见 https://github.com/example/x，您的额度已用完，请充值",
                    "translation_version": 2,
                },
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(generate_index, "TRANSLATIONS_CACHE", cache):
                data = generate_index._load_translations()
        self.assertEqual(data["2611.25525v1"]["abstract_zh"], "")
        self.assertEqual(data["2611.25525v1"]["title_zh"], "基于去噪图像矩的从头 cryo-EM 重建")


if __name__ == "__main__":
    unittest.main()
