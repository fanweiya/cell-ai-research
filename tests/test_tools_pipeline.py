from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import agent_explainers  # noqa: E402  # pyright: ignore[reportMissingImports]
import build_explainers as B  # noqa: E402  # pyright: ignore[reportMissingImports]

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

import generate_index  # noqa: E402  # pyright: ignore[reportMissingImports]

PID = "2607.07651v1"


def _valid_page_source(pid: str = PID) -> str:
    """构造一份满足 gate_page 全部结构要求的最小页面源。"""
    body_text = "细胞分割模型通过编码器提取图像特征，再由解码器恢复实例掩码。" * 8
    figures = "".join(
        f"<figure><svg viewBox=\"0 0 100 100\" aria-label=\"图{i}\"></svg>"
        f"<figcaption>图{i}说明</figcaption></figure>"
        for i in range(1, 4)
    )
    return f"""<!doctype html>
<html lang="zh-CN" data-register="paper">
<head><link rel="stylesheet" href="kit.css" data-ve-kit></head>
<body>
<h1>测试图解页</h1>
<p>{body_text}</p>
<section id="problem"><p>{body_text}</p></section>
<section id="mechanism"><p>{body_text}</p>{figures}</section>
<section id="results"><p>{body_text}</p></section>
<section id="limits"><p>{body_text}</p></section>
<section id="remember"><p>{body_text}</p></section>
<section id="design"><p>{body_text}</p></section>
<a href="https://arxiv.org/abs/{pid}">arXiv</a>
<a href="index.html#paper-{pid}">返回索引</a>
</body>
</html>"""


class ResultIndexTests(unittest.TestCase):
    def test_result_index_groups_suffixes_by_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp)
            (results / f"{PID}_task_analysis.json").write_text("{}", encoding="utf-8")
            (results / f"{PID}_gread.json").write_text("{}", encoding="utf-8")
            (results / "2608.00001v2_algorithm_analysis.json").write_text("{}", encoding="utf-8")
            (results / "notes.txt").write_text("ignored", encoding="utf-8")
            with patch.object(B, "RESULTS", results):
                index = B.result_index()
        self.assertEqual(sorted(index), [PID, "2608.00001v2"])
        self.assertEqual(sorted(index[PID]), ["gread", "task_analysis"])
        self.assertEqual(index["2608.00001v2"]["algorithm_analysis"].name,
                         "2608.00001v2_algorithm_analysis.json")

    def test_result_index_missing_dir_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(B, "RESULTS", Path(tmp) / "nope"):
                self.assertEqual(B.result_index(), {})


class GatePageTests(unittest.TestCase):
    def test_valid_page_has_no_problems(self):
        problems = B.gate_page(_valid_page_source(), PID, {})
        self.assertEqual(problems, [])

    def test_empty_source_reports_structure_problems(self):
        problems = B.gate_page("not a page", PID, {})
        self.assertTrue(any("doctype" in p for p in problems))
        self.assertTrue(any("</html>" in p for p in problems))
        self.assertTrue(any("data-ve-kit" in p for p in problems))
        self.assertTrue(any("data-register" in p for p in problems))
        self.assertTrue(any("至少三张图" in p for p in problems))
        self.assertTrue(any("版块" in p for p in problems))
        self.assertTrue(any("h1" in p for p in problems))
        self.assertTrue(any("arXiv" in p for p in problems))
        self.assertTrue(any("返回索引" in p for p in problems))

    def test_script_tag_is_rejected(self):
        source = _valid_page_source().replace("</body>", "<script>alert(1)</script></body>")
        problems = B.gate_page(source, PID, {})
        self.assertIn("页面源不能包含 <script>", problems)

    def test_missing_section_id_is_reported(self):
        source = _valid_page_source().replace('id="limits"', 'id="other"')
        problems = B.gate_page(source, PID, {})
        self.assertIn('缺少版块 id="limits"', problems)


class WriteManifestTests(unittest.TestCase):
    def test_write_manifest_updates_entries_and_failures_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            manifest_path.write_text(json.dumps({
                "entries": {"old_pid": {"generator": "agent"}},
                "failures": {"old_pid": {"at": "t", "error": "old"}},
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(B, "MANIFEST", manifest_path):
                agent_explainers.write_manifest(PID, {"generator": "agent"}, None)
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                self.assertIn(PID, data["entries"])
                self.assertIn("old_pid", data["entries"])
                self.assertNotIn(PID, data["failures"])
                self.assertIn("old_pid", data["failures"])
                self.assertFalse(manifest_path.with_name(manifest_path.name + ".tmp").exists())

                agent_explainers.write_manifest("2608.00001", None, "boom")
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                self.assertEqual(data["failures"]["2608.00001"]["error"], "boom")
                self.assertIn(PID, data["entries"])

    def test_write_manifest_creates_file_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            with patch.object(B, "MANIFEST", manifest_path):
                agent_explainers.write_manifest(PID, {"generator": "agent"}, "first failure")
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertIn(PID, data["entries"])
            self.assertIn(PID, data["failures"])


class PrepareTests(unittest.TestCase):
    def _setup_dirs(self, tmp):
        prompts = Path(tmp) / "prompts"
        prompts.mkdir()
        (prompts / "agent.md").write_text("<编号> {{ROOT}}", encoding="utf-8")
        agent_dir = Path(tmp) / "agent"
        patches = [
            patch.object(agent_explainers, "AGENT_DIR", agent_dir),
            patch.object(agent_explainers, "PROMPTS", prompts),
            patch.object(agent_explainers.B, "build_pack", return_value="pack"),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        return agent_dir

    def test_prepare_clean_returns_no_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._setup_dirs(tmp)
            work, prompt, warning = agent_explainers.prepare(PID, {}, {}, {}, {})
            self.assertTrue(prompt.startswith(PID))
            self.assertIsNone(warning)
            self.assertFalse((work / "repo").exists())

    def test_prepare_cleanup_failure_moves_residual_aside(self):
        # 回归 #406：清理失败留下半删残留时，改名移 aside 再 clone，
        # 并把经过返回给调用方写进 manifest，而不是只打印 stderr 就继续。
        with tempfile.TemporaryDirectory() as tmp:
            agent_dir = self._setup_dirs(tmp)
            repo = agent_dir / PID / "repo"
            repo.mkdir(parents=True)
            (repo / "keep.txt").write_text("stale", encoding="utf-8")
            with patch.object(
                agent_explainers, "remove_path_force",
                side_effect=OSError("permission denied"),
            ):
                work, _prompt, warning = agent_explainers.prepare(PID, {}, {}, {}, {})
            self.assertIsNotNone(warning)
            self.assertIn("清理", warning)
            self.assertFalse(repo.exists())
            stale = sorted((agent_dir / PID).glob("repo.stale-*"))
            self.assertEqual(len(stale), 1)
            self.assertEqual((stale[0] / "keep.txt").read_text(encoding="utf-8"), "stale")

    def test_prepare_cleanup_and_rename_failure_raises(self):
        # 回归 #406：残留移 aside 也失败时抛错，由调用方记进 manifest 的 failures。
        with tempfile.TemporaryDirectory() as tmp:
            self._setup_dirs(tmp)
            repo = Path(tmp) / "agent" / PID / "repo"
            repo.mkdir(parents=True)
            with (
                patch.object(
                    agent_explainers, "remove_path_force",
                    side_effect=OSError("permission denied"),
                ),
                patch("os.rename", side_effect=OSError("busy")),
            ):
                with self.assertRaises(RuntimeError):
                    agent_explainers.prepare(PID, {}, {}, {}, {})


class LoadTranslationsWrapperTests(unittest.TestCase):
    """回归 #587/#632/#633：图解工具必须经 build_explainers.load_translations
    走 generate_index 的清洗路径；包装器本身、缓存损坏守卫与导入失败口径
    都要有测试，调用点改回直读或守卫被删时测试必须失败。"""

    QUOTA_TEXT = (
        "近 7 天免费额度已用完，预计11月28日 08:31 恢复。开通订阅畅享更多额度。\n\n"
        "[开通豆包订阅](https://www.doubao.com/member/subscription"
        "?com_quota_cost_fk_id=1153121480141652732&custom_tracing_extra=%7B%7D)"
    )

    def _patched_cache(self, tmp, payload):
        cache = Path(tmp) / "translations.json"
        if isinstance(payload, str):
            cache.write_text(payload, encoding="utf-8")
        else:
            cache.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return patch.object(generate_index, "TRANSLATIONS_CACHE", cache)

    def test_wrapper_clears_provider_error_and_keeps_legit(self):
        payload = {
            "2611.25525v1": {
                "title_zh": "基于豆包大模型的细胞图像分割方法",
                "abstract_zh": self.QUOTA_TEXT,
                "translation_version": 2,
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            with self._patched_cache(tmp, payload):
                data = B.load_translations()
        self.assertEqual(data["2611.25525v1"]["abstract_zh"], "")
        self.assertEqual(data["2611.25525v1"]["title_zh"], "基于豆包大模型的细胞图像分割方法")

    def test_wrapper_raises_on_missing_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "nope.json"
            with patch.object(generate_index, "TRANSLATIONS_CACHE", missing):
                with self.assertRaises(RuntimeError):
                    B.load_translations()

    def test_wrapper_raises_on_corrupt_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self._patched_cache(tmp, "{不是合法 JSON"):
                with self.assertRaises(RuntimeError):
                    B.load_translations()

    def test_wrapper_raises_on_non_dict_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self._patched_cache(tmp, "[1, 2, 3]"):
                with self.assertRaises(RuntimeError):
                    B.load_translations()

    def test_wrapper_raises_when_generate_index_unimportable(self):
        # #587 口径：导入失败直接报错，不静默回退直读原始缓存。
        with patch.dict(sys.modules, {"generate_index": None}):
            with self.assertRaises(RuntimeError):
                B.load_translations()

    def test_call_sites_use_wrapper(self):
        # 两处调用点必须走带审计的包装器（清洗路径），改回 load_json 直读即失败。
        self.assertIn("B.load_translations_with_audit()", Path(agent_explainers.__file__).read_text(encoding="utf-8"))
        build_src = Path(B.__file__).read_text(encoding="utf-8")
        self.assertIn("translations, cleared_fields = load_translations_with_audit()", build_src)
        self.assertNotIn("load_json(TRANSLATIONS)", build_src)

    def test_wrapper_returns_cleared_audit_and_stays_silent(self):
        # #631 N2：被清空字段须经 cleared 结构化返回供调用方落 manifest；
        # 包装器本身不再打印第二条 WARN（全仓只留 generate_index 一处）。
        payload = {"2611.25525v1": {"abstract_zh": self.QUOTA_TEXT}}
        with tempfile.TemporaryDirectory() as tmp:
            with self._patched_cache(tmp, payload):
                out = io.StringIO()
                with redirect_stdout(out):
                    data, cleared = B.load_translations_with_audit()
        self.assertEqual(data["2611.25525v1"]["abstract_zh"], "")
        self.assertEqual(cleared, ["2611.25525v1:abstract_zh"])
        self.assertNotIn("[WARN]", out.getvalue())

    def test_generate_index_load_translations_warns_exactly_once(self):
        # #631 N2：generate_index._load_translations 是唯一 WARN 入口，
        # 同一次清洗不得在两个文件里各打一条同义告警。
        payload = {"2611.25525v1": {"abstract_zh": self.QUOTA_TEXT}}
        with tempfile.TemporaryDirectory() as tmp:
            with self._patched_cache(tmp, payload):
                out = io.StringIO()
                with redirect_stdout(out):
                    generate_index._load_translations()
        self.assertEqual(out.getvalue().count("[WARN]"), 1)

    def test_record_cleared_translations_lands_in_manifest(self):
        # #631 N2：审计并入 manifest 独立键、落盘回读仍在（自动化路径
        # capture_output 丢弃 stdout，只认盘上 manifest）；重复上报不堆叠。
        manifest = {"entries": {}, "failures": {}}
        changed = B.record_cleared_translations(
            manifest, ["2611.25525v1:abstract_zh", "2611.25525v1:title_zh"])
        self.assertEqual(changed, ["2611.25525v1"])
        record = manifest["translation_cleared"]["2611.25525v1"]
        self.assertEqual(sorted(record["fields"]), ["abstract_zh", "title_zh"])
        self.assertIn("at", record)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            reloaded = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(
            reloaded["translation_cleared"]["2611.25525v1"]["fields"], record["fields"])
        self.assertEqual(
            B.record_cleared_translations(manifest, ["2611.25525v1:abstract_zh"]), [])
        self.assertEqual(B.record_cleared_translations(manifest, []), [])


class SharedTranslationQualityTests(unittest.TestCase):
    """回归 #631 N3/N5：供应商错误判定只有 translation_quality 一份实现，
    generate_index 与 validate_translations 必须用同一份，不许再出现
    手工同步的第二份（兜底副本曾与主实现漂移且缺 isinstance 守卫）。"""

    CORPUS = [
        ("近 7 天免费额度已用完，预计11月28日恢复。开通订阅畅享更多额度。", True),
        ("基于豆包大模型的细胞图像分割方法", False),
        ("面向会员制众包标注平台的细胞图像标注质量控制方法", False),
        ("Your quota is insufficient, please check your subscription status.", True),
        ("代码见 https://github.com/example/repo，实验效果显著提升", False),
        ("代码与演示见 https://a.com/pay-x 与 https://b.com/pay-y 两个页面", False),
        ("详情见 https://www.doubao.com/chat 与 https://example.com/pay 页面", True),
        ("", False),
        (123, False),
        (None, False),
    ]

    def test_all_entry_points_use_the_single_implementation(self):
        import translation_quality
        import validate_translations
        self.assertIs(generate_index._looks_like_provider_error,
                      translation_quality.looks_like_provider_error)
        self.assertIs(generate_index._is_usable_translation,
                      translation_quality.is_usable_translation)
        self.assertIs(validate_translations._looks_like_provider_error,
                      translation_quality.looks_like_provider_error)
        self.assertIs(validate_translations._is_usable_translation,
                      translation_quality.is_usable_translation)

    def test_validator_and_pipeline_agree_on_corpus(self):
        import validate_translations
        for text, expected in self.CORPUS:
            self.assertEqual(
                validate_translations._looks_like_provider_error(text), expected, text)
            self.assertEqual(
                generate_index._looks_like_provider_error(text), expected, text)

    def test_validator_reports_non_string_fields_instead_of_crashing(self):
        # 旧兜底副本缺 isinstance 守卫：title_zh 为 list 时 TypeError 崩溃，
        # 而不是把该条报为不合格。
        import validate_translations
        problems = validate_translations.validate(
            {"2611.25525v1": {"title_zh": ["不是字符串"]}})
        self.assertEqual(len(problems), 1)
        self.assertIn("title_zh", problems[0])


if __name__ == "__main__":
    unittest.main()
