import json
import os
import queue
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

CRON_TIMEOUT = 10800
PRE_SITE_RESERVE = 1200
EXPLAINER_TIMEOUT = 4800
BUILD_TIMEOUT = 3600
PUBLISH_TIMEOUT = 600
SHUTDOWN_GRACE = 5


def _terminate_process_group(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        process.terminate()
    try:
        process.wait(timeout=SHUTDOWN_GRACE)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        process.kill()
    process.wait()


def run_logged(command, timeout, log_path, env_extra=None):
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    output_queue = queue.Queue()
    tail = []
    child_env = dict(os.environ)
    child_env["PYTHONUNBUFFERED"] = "1"
    if env_extra:
        child_env.update(env_extra)
    started = time.monotonic()
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        log.write(json.dumps({"event": "start", "command": command, "timeout": timeout}, ensure_ascii=False) + "\n")
        log.flush()
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=child_env,
            start_new_session=True,
        )

        def reader():
            assert process.stdout is not None
            for line in process.stdout:
                output_queue.put(line)
            output_queue.put(None)

        reader_thread = threading.Thread(target=reader, daemon=True)
        reader_thread.start()
        while True:
            elapsed = time.monotonic() - started
            if elapsed >= timeout:
                _terminate_process_group(process)
                reader_thread.join(timeout=SHUTDOWN_GRACE)
                while True:
                    try:
                        line = output_queue.get_nowait()
                    except queue.Empty:
                        break
                    if line is not None:
                        tail.append(line)
                        del tail[:-400]
                        log.write(line)
                log.write(json.dumps({"event": "timeout", "elapsed_seconds": round(elapsed, 3)}, ensure_ascii=False) + "\n")
                log.flush()
                if process.stdout is not None:
                    process.stdout.close()
                raise subprocess.TimeoutExpired(command, timeout, output="".join(tail))
            try:
                line = output_queue.get(timeout=min(0.5, max(0.01, timeout - elapsed)))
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
        return_code = process.wait()
        reader_thread.join(timeout=SHUTDOWN_GRACE)
        if process.stdout is not None:
            process.stdout.close()
        elapsed = time.monotonic() - started
        log.write(json.dumps({"event": "finish", "returncode": return_code, "elapsed_seconds": round(elapsed, 3)}, ensure_ascii=False) + "\n")
        log.flush()
    return subprocess.CompletedProcess(command, return_code, "".join(tail), "")


def _unique_tmp_path(path):
    """同目录唯一临时名（pid+uuid）：并发写同一目标不共用固定 .tmp 互相踩。"""
    return path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")


def mark_site_pending(pending_path, needs_build=True):
    pending_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = _unique_tmp_path(pending_path)
    try:
        temporary.write_text(json.dumps({'needs_build': needs_build}), encoding='utf-8')
        temporary.replace(pending_path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def update_site(evidence, changed, project, pending_path, run_stage, build_command, explainer_command=None):
    evidence['publish_status'] = '未执行（页面无变化）'
    if changed:
        mark_site_pending(pending_path)
    if not pending_path.exists():
        return
    try:
        raw_state = json.loads(pending_path.read_text(encoding='utf-8'))
        state = raw_state if isinstance(raw_state, dict) else {}
    except (json.JSONDecodeError, OSError, ValueError):
        state = {'needs_build': True}
    if state.get('needs_build', True):
        if explainer_command is not None:
            try:
                generated = run_stage(
                    explainer_command,
                    timeout=EXPLAINER_TIMEOUT,
                )
                if generated.returncode:
                    raise RuntimeError(
                        (generated.stderr or generated.stdout or '非零退出码')[-500:]
                    )
                evidence['explainer_status'] = '已补齐'
            except subprocess.TimeoutExpired as exc:
                evidence['explainer_status'] = '超时'
                tail = (getattr(exc, 'output', '') or '')[-500:]
                evidence['errors'].append(
                    f'解读页生成超时（{EXPLAINER_TIMEOUT}s），本次先构建已有页面：{tail}'
                )
            except Exception as exc:
                evidence['explainer_status'] = '失败'
                evidence['errors'].append(f'解读页生成失败，本次先构建已有页面：{exc}')
        try:
            result = run_stage(
                build_command,
                timeout=BUILD_TIMEOUT,
            )
            if result.returncode:
                raise RuntimeError((result.stderr or result.stdout or '非零退出码')[-500:])
            index_path = project / 'index.html'
            if index_path.exists():
                generated_html = index_path.read_text(encoding='utf-8')
                if '100dvh' not in generated_html:
                    raise AssertionError('生成产物缺少 100dvh 视口高度定义')
                # 截断检测：完整页面必然以 </html> 结尾且包含大量论文卡片；
                # 仅检查头部标记查不出写一半被终止的情况。
                if not generated_html.rstrip().endswith('</html>'):
                    raise AssertionError('生成产物不完整：缺少结尾 </html> 标记')
                card_count = generated_html.count('class="card"')
                if card_count < 100:
                    raise AssertionError(f'生成产物论文卡片数量异常：{card_count}')
        except subprocess.TimeoutExpired as exc:
            evidence['index_status'] = '失败'
            evidence['publish_status'] = '未执行（生成失败）'
            tail = (getattr(exc, 'output', '') or '')[-500:]
            evidence['errors'].append(
                f'网页生成超时（{BUILD_TIMEOUT}s），完整日志 logs/cron-index-build.log：{tail}'
            )
            return
        except Exception as exc:
            evidence['index_status'] = '失败'
            evidence['publish_status'] = '未执行（生成失败）'
            evidence['errors'].append(f'网页生成失败，已保留待重试状态：{exc}')
            return
        evidence['index_status'] = '已更新'
        mark_site_pending(pending_path, False)
    else:
        evidence['index_status'] = '复用上次已生成页面'
    try:
        result = run_stage(
            ['bash', str(project / 'publish_cf_pages.sh')],
            timeout=PUBLISH_TIMEOUT,
        )
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout or '非零退出码')[-500:])
    except Exception as exc:
        evidence['publish_status'] = '失败（下次重试）'
        evidence['errors'].append(f'Cloudflare 发布失败，研究数据已保留：{exc}')
        return
    evidence['publish_status'] = '已发布'
    evidence['site_updated'] = True
    pending_path.unlink(missing_ok=True)
