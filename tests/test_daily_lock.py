"""--since 基线读失败报错、backfill/jev 独立入口共用 .daily.lock 的回归测试。"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 本地缺依赖时给最小桩，CI 装了真依赖则不用桩。
if importlib.util.find_spec("dotenv") is None:
    _dotenv = types.ModuleType("dotenv")
    _dotenv.load_dotenv = lambda *a, **k: False
    sys.modules["dotenv"] = _dotenv
if importlib.util.find_spec("requests") is None:
    sys.modules["requests"] = types.ModuleType("requests")
if importlib.util.find_spec("bs4") is None:
    _bs4 = types.ModuleType("bs4")
    _bs4.BeautifulSoup = object
    sys.modules["bs4"] = _bs4

import backfill_analysis  # noqa: E402
import jev_evaluator  # noqa: E402
import verified_daily  # noqa: E402


def _load_validate():
    spec = importlib.util.spec_from_file_location(
        "validate_translations", ROOT / "tools" / "validate_translations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ValidateSinceBaselineTests(unittest.TestCase):
    def test_bad_ref_raises_instead_of_empty_baseline(self):
        module = _load_validate()
        failed = subprocess.CompletedProcess([], 128, "", "fatal: bad revision")
        with patch.object(module.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(ValueError, "读基线 nope .*失败"):
                module._load_at_ref("nope")

    def test_non_json_baseline_raises(self):
        module = _load_validate()
        ok = subprocess.CompletedProcess([], 0, "not json", "")
        with patch.object(module.subprocess, "run", return_value=ok):
            with self.assertRaisesRegex(ValueError, "不是合法 JSON"):
                module._load_at_ref("HEAD")

    def test_main_exits_1_on_bad_baseline(self):
        module = _load_validate()
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text("{}", encoding="utf-8")
            failed = subprocess.CompletedProcess([], 128, "", "fatal: bad revision")
            with patch.object(module, "TRANSLATIONS", cache), \
                    patch.object(module.subprocess, "run", return_value=failed), \
                    patch.object(sys, "argv", ["validate_translations.py", "--since", "nope"]):
                self.assertEqual(module.main(), 1)

    def test_main_ok_with_valid_baseline(self):
        module = _load_validate()
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "translations.json"
            cache.write_text(json.dumps({"2601.00001": {}}), encoding="utf-8")
            ok = subprocess.CompletedProcess([], 0, "{}", "")
            with patch.object(module, "TRANSLATIONS", cache), \
                    patch.object(module.subprocess, "run", return_value=ok), \
                    patch.object(sys, "argv", ["validate_translations.py", "--since", "HEAD"]):
                self.assertEqual(module.main(), 0)


@unittest.skipIf(sys.platform == "win32", "flock 语义用例只在 POSIX 跑")
class DailyLockTests(unittest.TestCase):
    def _hold(self, evidence: Path):
        import fcntl
        evidence.mkdir(parents=True, exist_ok=True)
        handle = (evidence / ".daily.lock").open("a+")
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(handle.close)
        return handle

    def test_both_entries_blocked_by_held_daily_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp) / "evidence"
            self._hold(evidence)
            env = {"CELL_AI_EVIDENCE_DIR": str(evidence)}
            with patch.dict(os.environ, env):
                os.environ.pop("CELL_AI_DAILY_LOCK_HELD", None)
                with self.assertRaises(backfill_analysis.DailyLockBusy):
                    with backfill_analysis.daily_lock(Path(tmp)):
                        pass
                with self.assertRaises(jev_evaluator.DailyLockBusy):
                    with jev_evaluator.daily_lock(Path(tmp)):
                        pass

    def test_parent_held_marker_skips_reacquire(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp) / "evidence"
            self._hold(evidence)
            env = {"CELL_AI_EVIDENCE_DIR": str(evidence), "CELL_AI_DAILY_LOCK_HELD": "1"}
            with patch.dict(os.environ, env):
                with backfill_analysis.daily_lock(Path(tmp)):
                    pass
                with jev_evaluator.daily_lock(Path(tmp)):
                    pass

    def test_free_lock_acquires_and_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"CELL_AI_EVIDENCE_DIR": str(Path(tmp) / "evidence")}
            with patch.dict(os.environ, env):
                os.environ.pop("CELL_AI_DAILY_LOCK_HELD", None)
                with backfill_analysis.daily_lock(Path(tmp)):
                    with self.assertRaises(jev_evaluator.DailyLockBusy):
                        with jev_evaluator.daily_lock(Path(tmp)):
                            pass
                # 释放后另一入口可抢
                with jev_evaluator.daily_lock(Path(tmp)):
                    pass


class VerifiedDailyChildEnvTests(unittest.TestCase):
    def test_backfill_and_jev_children_get_held_marker(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        for name in ("backfill_analysis.py", "jev_evaluator.py"):
            with patch.object(verified_daily.subprocess, "run", return_value=done) as runner:
                verified_daily.run([sys.executable, str(ROOT / name)])
            self.assertEqual(runner.call_args.kwargs["env"]["CELL_AI_DAILY_LOCK_HELD"], "1")

    def test_other_children_get_no_marker(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with patch.object(verified_daily.subprocess, "run", return_value=done) as runner, \
                patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CELL_AI_DAILY_LOCK_HELD", None)
            verified_daily.run([sys.executable, str(ROOT / "subagent.py")])
        self.assertNotIn("env", runner.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
