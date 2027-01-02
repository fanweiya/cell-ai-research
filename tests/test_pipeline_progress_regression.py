import concurrent.futures
import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import daily_site_update
import generate_index
import subagent
import verified_daily
from tools import agent_explainers, build_explainer_index


ROOT = Path(__file__).resolve().parents[1]
SUCCESS_LOG = ROOT / "logs" / "test-real-stage-success.log"
TIMEOUT_LOG = ROOT / "logs" / "test-real-stage-timeout.log"


class PipelineProgressRegressionTests(unittest.TestCase):
    def tearDown(self):
        SUCCESS_LOG.unlink(missing_ok=True)
        TIMEOUT_LOG.unlink(missing_ok=True)

    def test_site_stage_budget_keeps_cron_reserve(self):
        total = (
            daily_site_update.PRE_SITE_RESERVE
            + daily_site_update.EXPLAINER_TIMEOUT
            + daily_site_update.BUILD_TIMEOUT
            + daily_site_update.PUBLISH_TIMEOUT
        )
        self.assertEqual(total, 10200)
        self.assertLess(total, daily_site_update.CRON_TIMEOUT)

    def test_explainer_command_runs_one_bounded_concurrent_batch(self):
        command = verified_daily.explainer_command("/usr/bin/python3", limit=30)
        batch = int(command[command.index("--limit") + 1])
        concurrency = int(command[command.index("--concurrency") + 1])
        self.assertIn("--missing", command)
        self.assertEqual(batch, 10)
        self.assertEqual(concurrency, batch)
        self.assertEqual(batch, verified_daily.EXPLAINER_BATCH_SIZE)
        self.assertEqual(concurrency, verified_daily.EXPLAINER_CONCURRENCY)

    def test_explainer_command_respects_smaller_missing_count(self):
        command = verified_daily.explainer_command("/usr/bin/python3", limit=3)
        batch = int(command[command.index("--limit") + 1])
        concurrency = int(command[command.index("--concurrency") + 1])
        self.assertEqual(batch, 3)
        self.assertEqual(concurrency, 10)

    def test_explainer_stage_outlives_each_agent(self):
        self.assertEqual(daily_site_update.EXPLAINER_TIMEOUT, 4800)
        self.assertEqual(agent_explainers.AGENT_TIMEOUT, 4200)
        self.assertGreater(
            daily_site_update.EXPLAINER_TIMEOUT,
            agent_explainers.AGENT_TIMEOUT,
        )

    def test_initial_and_repair_calls_share_one_paper_deadline(self):
        run_parameters = inspect.signature(agent_explainers.run_agent).parameters
        repair_parameters = inspect.signature(agent_explainers.repair).parameters
        self.assertIn("deadline", run_parameters)
        self.assertIn("deadline", repair_parameters)
        self.assertNotIn(
            "deadline = started + AGENT_TIMEOUT",
            inspect.getsource(agent_explainers.run_agent),
        )
        self.assertIn(
            "deadline",
            inspect.getsource(agent_explainers.repair),
        )
        main_source = inspect.getsource(agent_explainers.main)
        self.assertIn("F.insert_for(", main_source)
        self.assertIn("timeout=_remaining_paper_time(deadline)", main_source)
        self.assertIn("final_source, final_problems = _validate_page", main_source)
        self.assertIn("timeout", inspect.signature(agent_explainers.F.render).parameters)

    def test_existing_draft_prompt_continues_latest_material_and_project_gates(self):
        pid = "2612.30657v1"
        instructions = (agent_explainers.PROMPTS / "agent.md").read_text(encoding="utf-8")
        self.assertIn("tools/agent_explainers.py --check-draft <编号>", instructions)
        issues = ["正文汉字 4866，最多 3000", "请在机制章节提供有出处的原创机制图与方法对比图"]
        prompt = agent_explainers._prompt_for_existing_draft(instructions, pid, issues)
        for issue in issues:
            self.assertIn(issue, prompt)
        self.assertIn(f"{pid}.src.html", prompt)
        self.assertIn("继续现有页面", prompt)
        self.assertIn("最新 paper.md", prompt)
        self.assertIn("gate_page", prompt)
        self.assertIn("cjk_count", prompt)
        self.assertIn("渲染器", prompt)
        self.assertIn("已经合格", prompt)

    def test_repository_report_request_budget_fits_index_build(self):
        default = inspect.signature(generate_index._llm_call).parameters["timeout"].default
        self.assertEqual(default, 90)
        connect, read = generate_index.CODE_SUMMARY_TIMEOUT
        self.assertGreater(read, default)
        routes = {generate_index.LLM_FALLBACK_MODEL, generate_index.LLM_MODEL}
        attempts = generate_index.CODE_SUMMARY_ATTEMPTS
        elapsed = (connect + read) * len(routes) * attempts + sum(2 * i for i in range(1, attempts))
        self.assertLess(elapsed, daily_site_update.BUILD_TIMEOUT)

    def test_site_update_uses_one_explicit_runner_interface(self):
        parameters = inspect.signature(daily_site_update.update_site).parameters
        self.assertIn("run_stage", parameters)
        source = inspect.getsource(daily_site_update.update_site)
        self.assertNotIn("_run_stage", source)
        self.assertNotIn("Path(project).resolve", source)

    def test_claude_command_streams_progress_without_model_override(self):
        command = agent_explainers._claude_command()
        self.assertIn("stream-json", command)
        self.assertIn("--verbose", command)
        self.assertIn("--include-partial-messages", command)
        self.assertNotIn("--model", command)

    def test_warning_retry_and_ping_do_not_hide_missing_progress(self):
        self.assertFalse(
            agent_explainers._is_progress_event(
                '[claude-code:unrecognized_model] {"model":"fast[1m]"}'
            )
        )
        self.assertFalse(
            agent_explainers._is_progress_event(
                json.dumps({"type": "system", "subtype": "api_retry"})
            )
        )
        self.assertFalse(
            agent_explainers._is_progress_event(
                json.dumps({"type": "stream_event", "event": {"type": "ping"}})
            )
        )
        self.assertTrue(
            agent_explainers._is_progress_event(
                json.dumps({"type": "stream_event", "event": {"type": "content_block_delta"}})
            )
        )
        self.assertLess(agent_explainers.AGENT_IDLE_TIMEOUT, agent_explainers.AGENT_TIMEOUT)

    def test_prompt_uses_gread_evidence_without_repository_copy(self):
        prompt = (ROOT / "tools" / "prompts" / "agent.md").read_text(encoding="utf-8")
        self.assertIn("gread", prompt)
        self.assertNotIn("git clone", prompt)

    def test_logged_runner_captures_real_subprocess_output(self):
        result = daily_site_update.run_logged(
            ["/usr/bin/python3", "-c", "print('stage-ready', flush=True)"],
            5,
            SUCCESS_LOG,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("stage-ready", result.stdout)
        self.assertIn('"event": "finish"', SUCCESS_LOG.read_text(encoding="utf-8"))

    def test_logged_runner_stops_real_process_group_on_timeout(self):
        command = [
            "/usr/bin/python3",
            "-c",
            (
                "import subprocess,time; "
                "p=subprocess.Popen(['/usr/bin/python3','-c','import time; time.sleep(30)']); "
                "print(p.pid, flush=True); time.sleep(30)"
            ),
        ]
        with self.assertRaises(subprocess.TimeoutExpired):
            daily_site_update.run_logged(command, 0.5, TIMEOUT_LOG)
        lines = TIMEOUT_LOG.read_text(encoding="utf-8").splitlines()
        child_pid = int(next(line for line in lines if line.isdigit()))
        deadline = time.monotonic() + 5
        while Path(f"/proc/{child_pid}").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(Path(f"/proc/{child_pid}").exists())


class ConcurrentAtomicWriteTests(unittest.TestCase):
    """固定 .tmp 改唯一名后：并发写同一目标不互相踩、不留临时文件。"""

    def test_unique_tmp_paths_never_collide(self):
        target = Path("/tmp/example/index.html")
        helpers = (
            generate_index._unique_tmp_path,
            daily_site_update._unique_tmp_path,
            subagent._unique_tmp_path,
            build_explainer_index._unique_tmp_path,
        )
        for helper in helpers:
            paths = [helper(target) for _ in range(200)]
            self.assertEqual(len(set(paths)), 200)
            for path in paths:
                self.assertEqual(path.parent, target.parent)
                self.assertTrue(path.name.startswith("index.html."))
                self.assertIn(f".{os.getpid()}.", path.name)
                self.assertTrue(path.name.endswith(".tmp"))

    def test_concurrent_progress_writes_keep_all_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "logs" / "index-pipeline-progress.json"
            with patch.object(generate_index, "PIPELINE_PROGRESS_LOG", log):
                generate_index._record_pipeline_stage("pipeline", "started")
                stages = [f"stage-{i}" for i in range(24)]
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    list(pool.map(
                        lambda stage: generate_index._record_pipeline_stage(stage, "completed"),
                        stages,
                    ))
            payload = json.loads(log.read_text(encoding="utf-8"))
            self.assertEqual(set(payload["stages"]), set(stages) | {"pipeline"})
            self.assertEqual(list(log.parent.glob("*.tmp")), [])

    def test_concurrent_figure_json_writes_leave_valid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "figures" / "2601.00001.json"
            payloads = [[{"i": i}] for i in range(24)]
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(
                    lambda payload: generate_index._write_figure_json(target, payload),
                    payloads,
                ))
            self.assertIn(json.loads(target.read_text(encoding="utf-8")), payloads)
            self.assertEqual(list(target.parent.glob("*.tmp")), [])

    def test_concurrent_mark_site_pending_leaves_valid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            pending = Path(tmp) / ".site-update-pending.json"
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(
                    lambda flag: daily_site_update.mark_site_pending(pending, flag),
                    [i % 2 == 0 for i in range(24)],
                ))
            self.assertIn(
                json.loads(pending.read_text(encoding="utf-8"))["needs_build"],
                (True, False),
            )
            self.assertEqual(list(pending.parent.glob("*.tmp")), [])


@unittest.skipIf(sys.platform == "win32", "flock 语义用例只在 POSIX 跑")
class GenerateIndexDailyLockTests(unittest.TestCase):
    """generate_index 入口与 verified_daily 共用 .daily.lock。"""

    def _hold(self, evidence):
        import fcntl
        evidence.mkdir(parents=True, exist_ok=True)
        handle = (evidence / ".daily.lock").open("a+")
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(handle.close)
        return handle

    def test_held_daily_lock_blocks_independent_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp) / "evidence"
            self._hold(evidence)
            with patch.dict(os.environ, {"CELL_AI_EVIDENCE_DIR": str(evidence)}):
                os.environ.pop("CELL_AI_DAILY_LOCK_HELD", None)
                with self.assertRaises(generate_index.DailyLockBusy):
                    with generate_index.daily_lock(Path(tmp)):
                        pass
                with patch.object(generate_index, "_run_main") as run_main:
                    with self.assertRaises(SystemExit) as caught:
                        generate_index.main()
                self.assertEqual(caught.exception.code, 1)
                run_main.assert_not_called()

    def test_parent_held_marker_skips_reacquire(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp) / "evidence"
            self._hold(evidence)
            env = {"CELL_AI_EVIDENCE_DIR": str(evidence), "CELL_AI_DAILY_LOCK_HELD": "1"}
            with patch.dict(os.environ, env):
                with generate_index.daily_lock(Path(tmp)):
                    pass
                with patch.object(generate_index, "_run_main") as run_main:
                    generate_index.main()
                run_main.assert_called_once_with()

    def test_free_lock_acquires_and_blocks_nested(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"CELL_AI_EVIDENCE_DIR": str(Path(tmp) / "evidence")}
            with patch.dict(os.environ, env):
                os.environ.pop("CELL_AI_DAILY_LOCK_HELD", None)
                with generate_index.daily_lock(Path(tmp)):
                    with self.assertRaises(generate_index.DailyLockBusy):
                        with generate_index.daily_lock(Path(tmp)):
                            pass

    def test_verified_daily_passes_held_marker_to_generate_index_only(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with patch.object(verified_daily, "run_logged", return_value=done) as runner:
            verified_daily.run([sys.executable, str(ROOT / "generate_index.py")])
        self.assertEqual(
            runner.call_args.kwargs["env_extra"], {"CELL_AI_DAILY_LOCK_HELD": "1"}
        )
        with patch.object(verified_daily, "run_logged", return_value=done) as runner:
            verified_daily.run([sys.executable, str(ROOT / "tools" / "agent_explainers.py")])
        self.assertIsNone(runner.call_args.kwargs["env_extra"])


if __name__ == "__main__":
    unittest.main()
