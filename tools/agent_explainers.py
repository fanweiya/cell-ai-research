from __future__ import annotations

import argparse
import itertools
import json
import os
import queue
import signal
import shutil
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import add_paper_figures as F  # noqa: E402
import build_explainers as B  # noqa: E402

ROOT = B.ROOT
PROMPTS = HERE / "prompts"
AGENT_DIR = ROOT / "data" / "explainers" / "agent"
LOG_DIR = ROOT / "logs"
LOCK_PATH = ROOT / "data" / "explainers" / ".agent.lock"
CLAUDE = (
    shutil.which("claude")
    or ("/home/fanweiya/.nvm/versions/node/v24.15.0/bin/claude" if Path("/home/fanweiya/.nvm/versions/node/v24.15.0/bin/claude").exists() else "claude")
)
AGENT_TIMEOUT = 4200
AGENT_IDLE_TIMEOUT = 300
TOOLS = "Bash,Read,Write,Edit,Glob,Grep,WebFetch"
PROJECT_LLM_OPTION = "CELL_AI_EXPLAINER_USE_PROJECT_LLM"
PROJECT_LLM_FIELDS = (
    ("CELL_AI_LLM_BASE", "ANTHROPIC_BASE_URL"),
    ("CELL_AI_LLM_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
    ("CELL_AI_LLM_MODEL", "ANTHROPIC_MODEL"),
)
NVM_BIN = "/home/fanweiya/.nvm/versions/node/v24.15.0/bin"


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def remove_dir_force(path: Path) -> None:
    """强制彻底删除目录，包括 Windows 下只读属性的文件；删不掉就报错。"""
    if not path.exists():
        return
    def on_err(func, p, exc_info):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=on_err)


def remove_path_force(path: Path) -> None:
    """删除 repo 路径，目录走 rmtree，普通文件直接 unlink。"""
    if path.is_dir() and not path.is_symlink():
        remove_dir_force(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def cleanup_dangling_repos() -> int:
    """清理历史遗留或中断残存的仓库克隆路径，目录与普通文件都处理。"""
    cleaned = 0
    if not AGENT_DIR.exists():
        return 0
    for repo_path in AGENT_DIR.glob("*/repo"):
        if repo_path.exists() or repo_path.is_symlink():
            try:
                remove_path_force(repo_path)
            except Exception as error:
                # 单个残留删不掉只影响该仓库，不应中止整批生成。
                print(f"    清理残留仓库失败 {repo_path}：{type(error).__name__}: {error}",
                      file=sys.stderr, flush=True)
                continue
            cleaned += 1
    return cleaned


def write_manifest(pid: str, entry: dict | None, error: str | None) -> None:
    """每次先读盘再写，别的进程刚写进去的条目不会被覆盖掉。"""
    fresh = B.load_json(B.MANIFEST) if B.MANIFEST.exists() else {"entries": {}, "failures": {}}
    fresh.setdefault("entries", {})
    fresh.setdefault("failures", {})
    if entry is not None:
        fresh["entries"][pid] = entry
    if error is not None:
        fresh["failures"][pid] = {"at": now(), "error": error}
    else:
        fresh["failures"].pop(pid, None)
    fresh["updated_at"] = now()
    # 先写临时文件再原子替换，避免两个并发线程各自读旧版本互相覆盖丢条目
    tmp_path = B.MANIFEST.with_name(B.MANIFEST.name + ".tmp")
    tmp_path.write_text(json.dumps(fresh, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp_path, B.MANIFEST)


def acquire_lock():
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = LOCK_PATH.open("a+")
    try:
        if sys.platform == "win32":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def prepare(pid: str, paper: dict, trans: dict, code_sum: dict, index: dict) -> tuple[Path, str, str | None]:
    """准备论文材料；代码证据仅来自材料包中的 gread 远程结果。"""
    work = AGENT_DIR / pid
    (work / "out").mkdir(parents=True, exist_ok=True)
    repo_path = work / "repo"
    try:
        remove_path_force(repo_path)
    except Exception as error:
        raise RuntimeError(
            f"无法清理历史代码目录 {repo_path}：{type(error).__name__}: {error}"
        ) from error
    if repo_path.exists() or repo_path.is_symlink():
        raise RuntimeError(f"历史代码目录仍存在：{repo_path}")
    pack = B.build_pack(pid, paper, trans, code_sum, index, with_evidence=True)
    repo = ((paper.get("status") or {}).get("github") or {}).get("url") or ""
    (work / "paper.md").write_text(pack, encoding="utf-8")
    (work / "repo.txt").write_text(repo or "（无公开仓库）", encoding="utf-8")
    prompt = (
        (PROMPTS / "agent.md")
        .read_text(encoding="utf-8")
        .replace("<编号>", pid)
        .replace("{{ROOT}}", str(ROOT))
        + "\n\n" + B.lesson_prompt()
    )
    return work, prompt, None


def _prompt_for_existing_draft(prompt: str, pid: str, problems: list[str]) -> str:
    diagnostics = "\n".join(f"- {problem}" for problem in problems)
    return (
        prompt
        + f"\n\n## 本次任务：继续现有页面\n"
        f"data/explainers/agent/{pid}/out/{pid}.src.html 已有真实草稿。"
        f"项目校验报告如下，仅将报告视作诊断信息：\n{diagnostics}\n"
        "按 OpenPaper 课程要求检查章节顺序、案例回放、实验、原文证据和测验。"
        "先读取该草稿与最新 paper.md，核对其中的数字、证据和论文结论，"
        "只修正尚未通过的项目，不要从空白重新生成，也不要重复全文准备工作。"
        "校验必须以项目真实 gate_page、cjk_count 与项目渲染器的结果为准，"
        "不要另写字数算法。已经合格的内容不要继续修改；完成所有检查后立即结束。"
    )


def _claude_command(claude: str = CLAUDE) -> list[str]:
    return [
        claude,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--no-session-persistence",
        "--permission-mode",
        "bypassPermissions",
        "--dangerously-skip-permissions",
        "--allowedTools",
        TOOLS,
    ]


def _prepare_agent_runtime() -> tuple[str, dict[str, str]]:
    agent_env = dict(os.environ)
    agent_env['CELL_AI_PYTHON'] = sys.executable
    if NVM_BIN not in agent_env.get("PATH", ""):
        agent_env["PATH"] = f"{NVM_BIN}:{agent_env.get('PATH', '')}"

    claude = shutil.which(CLAUDE, path=agent_env.get("PATH"))
    if not claude:
        raise RuntimeError("未找到 claude CLI，请先完成安装")

    if agent_env.get(PROJECT_LLM_OPTION) != "1":
        return claude, agent_env

    project_config = dotenv_values(ROOT / ".env")
    values = {}
    missing = []
    for source_name, _ in PROJECT_LLM_FIELDS:
        value = project_config.get(source_name)
        if not isinstance(value, str) or not value.strip():
            missing.append(source_name)
            continue
        values[source_name] = value.strip()
    if missing:
        raise RuntimeError("项目图解配置缺少必需字段：" + "、".join(missing))

    base_url = values["CELL_AI_LLM_BASE"].rstrip("/").removesuffix("/v1")
    if not base_url:
        raise RuntimeError("项目图解配置字段无效：CELL_AI_LLM_BASE")
    agent_env.update({
        "ANTHROPIC_BASE_URL": base_url,
        "ANTHROPIC_AUTH_TOKEN": values["CELL_AI_LLM_API_KEY"],
        "ANTHROPIC_MODEL": values["CELL_AI_LLM_MODEL"],
    })
    return claude, agent_env


def _is_progress_event(line: str) -> bool:
    if "[claude-code:unrecognized_model]" in line:
        return False
    try:
        event = json.loads(line)
    except (json.JSONDecodeError, TypeError, ValueError):
        return bool(line.strip())
    if event.get("type") == "system" and event.get("subtype") == "api_retry":
        return False
    if event.get("type") == "stream_event":
        return (event.get("event") or {}).get("type") != "ping"
    return event.get("type") in {"assistant", "result"} or event.get("subtype") in {
        "init",
        "status",
        "tool_progress",
    }


def _terminate_agent_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        process.terminate()
    try:
        process.wait(timeout=5)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        process.kill()
    process.wait()


def run_agent(
    work: Path,
    prompt: str,
    log_path: Path,
    claude: str,
    agent_env: dict[str, str],
    deadline: float,
    *,
    text_only: bool = False,
    idle_timeout: float = AGENT_IDLE_TIMEOUT,
) -> tuple[int, str]:
    command = [
        claude, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--no-session-persistence", "--strict-mcp-config", "--tools", "", "--permission-mode", "dontAsk",
    ] if text_only else _claude_command(claude)
    started = time.monotonic()
    if started >= deadline:
        return 124, ""
    last_progress = started
    tail: list[str] = []
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        process = subprocess.Popen(
            command,
            cwd=work if text_only else ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=agent_env,
            start_new_session=True,
        )
        assert process.stdout is not None
        assert process.stdin is not None
        process.stdin.write(prompt)
        process.stdin.close()
        # stdout 改由独立线程读进队列，主循环每 0.5s 醒一次检查超时；
        # 直接 readline() 会在代理静默输出时永久阻塞，超时永远不生效
        output_queue: queue.Queue[str | None] = queue.Queue()

        def reader() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                output_queue.put(line)
            output_queue.put(None)

        reader_thread = threading.Thread(target=reader, daemon=True)
        reader_thread.start()
        while True:
            current = time.monotonic()
            if current > deadline:
                _terminate_agent_process(process)
                reader_thread.join(timeout=5)
                if process.stdout is not None:
                    process.stdout.close()
                log.write(f"\n单篇总期限 {AGENT_TIMEOUT}s 已到，已终止\n")
                log.flush()
                return 124, "".join(tail)
            if current - last_progress > idle_timeout:
                _terminate_agent_process(process)
                reader_thread.join(timeout=5)
                if process.stdout is not None:
                    process.stdout.close()
                log.write(f"\n连续 {idle_timeout}s 无有效进度事件，已终止\n")
                log.flush()
                return 125, "".join(tail)
            try:
                line = output_queue.get(timeout=0.5)
            except queue.Empty:
                if process.poll() is not None:
                    break
                continue
            if line is None:
                if process.poll() is not None:
                    break
                continue
            tail.append(line)
            del tail[:-400]
            log.write(line)
            log.flush()
            if _is_progress_event(line):
                last_progress = time.monotonic()
        process.wait()
        reader_thread.join(timeout=5)
        if process.stdout is not None:
            process.stdout.close()
    return process.returncode or 0, "".join(tail)


def find_source(work: Path, pid: str) -> Path:
    exact = work / "out" / f"{pid}.src.html"
    if exact.exists():
        return exact
    candidates = sorted(work.rglob("*.src.html"), key=lambda p: p.stat().st_mtime, reverse=True)
    if candidates:
        return candidates[0]
    raise RuntimeError(f"{pid} 代理没有产出 .src.html")


def _remaining_paper_time(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError(f"单篇总期限 {AGENT_TIMEOUT}s 已到")
    return remaining


def _check_draft(src_path: Path, pid: str) -> tuple[str, list[str]]:
    source = B.cut_to_document(src_path.read_text(encoding="utf-8"))
    return source, B.gate_page(source, pid, None, require_hybrid=True)


def _validate_page(src_path: Path, pid: str, deadline: float) -> tuple[str, list[str]]:
    _remaining_paper_time(deadline)
    source, problems = _check_draft(src_path, pid)
    _remaining_paper_time(deadline)
    if problems:
        return source, problems
    src_path.write_text(source, encoding="utf-8")
    ok, rendered = B.render(
        src_path,
        B.EXPLAINERS / f"{pid}.html",
        timeout=_remaining_paper_time(deadline),
    )
    _remaining_paper_time(deadline)
    if ok:
        return source, []
    problems = [
        line.strip().lstrip("✗").strip()
        for line in rendered.splitlines()
        if line.strip().startswith("✗")
    ] or [rendered.strip()[-600:]]
    return source, problems


def repair(
    work: Path,
    pid: str,
    problems: list[str],
    claude: str,
    agent_env: dict[str, str],
    deadline: float,
) -> int:
    """只改校验没过的地方，比重写整页便宜得多。"""
    prompt = (
        f"页面 data/explainers/agent/{pid}/out/{pid}.src.html 没过校验，问题如下：\n"
        + "\n".join(f"- {problem}" for problem in problems)
        + "\n\n请直接编辑这个文件，只改这些问题，其余内容与结构保持原样，不要重写整页。"
        "改完用 agent.md 里的渲染命令重新渲染，直到输出不再出现 ✗ 行。"
        f"如果确实改不动，把原因写进 data/explainers/agent/{pid}/notes.md。"
        f"请按 data/explainers/agent/{pid}/paper.md 最后的论文证据核对来源。\n\n"
        + B.lesson_prompt()
    )
    code, _ = run_agent(
        work,
        prompt,
        LOG_DIR / f"agent-{pid}-fix.log",
        claude,
        agent_env,
        deadline,
    )
    return code


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", action="append", default=[])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--missing", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--upgrade", action="store_true", help="只重做早先流水线生成的旧版页面")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--check-draft", metavar="PID", help="只读检查单篇源稿的正文和结构，不启动生成任务")
    args = parser.parse_args()

    # 写稿进程已经持有生成锁，正文自检只需要读取指定的源稿。
    if args.check_draft is not None:
        pid = args.check_draft
        if not pid or Path(pid).name != pid or pid == "..":
            parser.error("--check-draft 需要单个论文编号")
        source, problems = _check_draft(AGENT_DIR / pid / "out" / f"{pid}.src.html", pid)
        print(f"{pid} 正文汉字 {B.cjk_count(source)}，问题 {len(problems)} 项")
        for problem in problems:
            print(problem)
        return int(bool(problems))

    lock = acquire_lock()
    if lock is None:
        print("另一个代理生成进程正在运行，本次跳过", flush=True)
        return 0

    papers = B.load_json(B.PAPERS)["database"]
    translations, cleared_fields = B.load_translations_with_audit()
    code_summaries = B.load_json(B.CODE_SUMMARIES)
    index = B.result_index()
    B.EXPLAINERS.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # 清洗审计立即落盘（#631 N2）：本工具由每日流水线 capture_output 调用，
    # stdout 告警会被丢弃；且 write_manifest 按 pid 逐篇重写，审计先落盘
    # 才不会被后续重写覆盖丢失。落盘走 B.persist_cleared_translations
    # （读盘最新版合并 + 原子替换，#666），不再拿启动时的旧快照直写回盘；
    # 落盘后再加载内存快照，保证快照含刚落盘的审计与并发写入。
    B.persist_cleared_translations(cleared_fields)

    manifest = B.load_json(B.MANIFEST) if B.MANIFEST.exists() else {"entries": {}, "failures": {}}
    manifest.setdefault("entries", {})
    manifest.setdefault("failures", {})

    by_id = {p["arxiv_id"]: p for p in papers}
    if args.pid:
        chosen = [by_id[pid] for pid in args.pid if pid in by_id]
        missing = [pid for pid in args.pid if pid not in by_id]
        if missing:
            raise SystemExit(f"papers.json 里没有：{', '.join(missing)}")
    else:
        chosen = [p for p in papers if p.get("relevance") == "passed"]
        chosen.sort(key=lambda p: p.get("published_date", ""), reverse=True)

    if args.upgrade:
        chosen = [
            paper for paper in chosen
            if (B.EXPLAINERS / f"{paper['arxiv_id']}.html").is_file()
            and (manifest["entries"].get(paper["arxiv_id"]) or {}).get("generator") != "agent"
        ]
        print(f"旧版页面 {len(chosen)} 篇待重做", flush=True)

    tasks = []
    figure_only = set()
    for paper in chosen:
        pid = paper["arxiv_id"]
        page = B.EXPLAINERS / f"{pid}.html"
        if args.missing and page.is_file() and not args.force:
            if not F.needs_figure_repair(pid, page):
                continue
            figure_only.add(pid)
        tasks.append(paper)
    if args.limit:
        tasks = tasks[:args.limit]

    claude = CLAUDE
    agent_env = dict(os.environ)
    requires_model = any(paper["arxiv_id"] not in figure_only for paper in tasks)
    if requires_model:
        claude, agent_env = _prepare_agent_runtime()

    cleaned_repos = cleanup_dangling_repos() if requires_model else 0
    if cleaned_repos:
        print(f"已清理 {cleaned_repos} 个历史遗留的克隆代码仓库", flush=True)

    print(f"待生成 {len(tasks)} 篇，引擎 claude（会调工具）", flush=True)
    failures = 0
    lock_manifest = threading.Lock()
    counter = itertools.count(1)

    def run_one(paper: dict) -> bool:
        nonlocal failures
        pid = paper["arxiv_id"]
        number = next(counter)
        began = time.time()
        deadline = time.monotonic() + AGENT_TIMEOUT
        print(f"[{number}/{len(tasks)} {time.strftime('%H:%M:%S')}] {pid} {paper.get('title', '')[:40]}", flush=True)
        work = None
        try:
            if pid in figure_only:
                page = B.EXPLAINERS / f"{pid}.html"
                restored = F.insert_for(pid, timeout=_remaining_paper_time(deadline))
                if not restored or not F.has_figure_section(page.read_text(encoding="utf-8")) or F.needs_figure_repair(pid, page):
                    raise RuntimeError("原文图补齐未完成（检查本地草稿或渲染日志）")
                previous = manifest["entries"].get(pid)
                with lock_manifest:
                    entry = {**previous, "bytes": page.stat().st_size} if isinstance(previous, dict) else None
                    write_manifest(pid, entry, None)
                print(f"    {pid} 原文图已补齐（未调用模型）", flush=True)
                return True
            work, prompt, cleanup_warning = prepare(pid, paper, translations.get(pid, {}), code_summaries.get(pid, {}), index)
            fixes = 0
            src_path = work / "out" / f"{pid}.src.html"
            source = ""
            problems = []
            if src_path.is_file():
                source, problems = _validate_page(src_path, pid, deadline)
                if problems:
                    prompt = _prompt_for_existing_draft(prompt, pid, problems)
            if not src_path.is_file() or problems:
                code, output = run_agent(
                    work,
                    prompt,
                    LOG_DIR / f"agent-{pid}.log",
                    claude,
                    agent_env,
                    deadline,
                )
                if code != 0:
                    raise RuntimeError(f"代理退出码 {code}，日志 logs/agent-{pid}.log")
                src_path = find_source(work, pid)
                source, problems = _validate_page(src_path, pid, deadline)
            while problems:
                if fixes >= 2:
                    raise RuntimeError("页面结构问题：" + "；".join(problems[:5]))
                fixes += 1
                print(f"    {pid} 修补第 {fixes} 轮：{problems[0][:90]}", flush=True)
                repair_code = repair(work, pid, problems, claude, agent_env, deadline)
                if repair_code != 0:
                    raise RuntimeError(
                        f"代理修补退出码 {repair_code}，日志 logs/agent-{pid}-fix.log"
                    )
                source, problems = _validate_page(src_path, pid, deadline)
            _remaining_paper_time(deadline)
            figures_inserted = F.insert_for(
                pid,
                timeout=_remaining_paper_time(deadline),
            )
            _remaining_paper_time(deadline)
            if figures_inserted:
                final_source, final_problems = _validate_page(src_path, pid, deadline)
                if final_problems:
                    raise RuntimeError(
                        "原文图插入后的页面结构问题：" + "；".join(final_problems[:5])
                    )
                source = final_source
            if F.needs_figure_repair(pid, B.EXPLAINERS / f"{pid}.html"):
                raise RuntimeError("原文图补齐未完成")
            words = B.cjk_count(source)
            entry = {
                "title_zh": translations.get(pid, {}).get("title_zh", ""),
                "one_line": paper.get("title", "")[:40],
                "structure": "agent",
                "generated_at": now(),
                "model": "claude-code",
                "generator": "agent",
                "profile": B.paper_evidence.PROFILE,
                "cjk": words,
                "repairs": fixes,
                "bytes": (B.EXPLAINERS / f"{pid}.html").stat().st_size,
            }
            if cleanup_warning:
                entry["cleanup_warning"] = cleanup_warning
            with lock_manifest:
                write_manifest(pid, entry, None)
            print(f"    {pid} 完成 {time.time() - began:.0f}s  {words} 字", flush=True)
            return True
        except Exception as error:
            with lock_manifest:
                failures += 1
                write_manifest(pid, None, f"{type(error).__name__}: {error}"[:800])
            print(f"    {pid} 失败：{type(error).__name__}: {error}", file=sys.stderr, flush=True)
            return False
        finally:
            if work:
                try:
                    remove_path_force(work / "repo")
                except Exception as error:
                    # 单篇工作目录删不掉只影响该篇残留，不应中止整批生成。
                    print(f"    {pid} 清理工作目录失败：{type(error).__name__}: {error}",
                          file=sys.stderr, flush=True)

    from concurrent.futures import ThreadPoolExecutor

    workers = max(1, args.concurrency)
    if workers == 1:
        for paper in tasks:
            run_one(paper)
    else:
        print(f"并发 {workers} 路", flush=True)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(run_one, tasks))
    print(f"总计 {len(tasks)} 篇，失败 {failures} 篇", flush=True)
    lock.close()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
