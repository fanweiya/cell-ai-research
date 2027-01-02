from __future__ import annotations

import hashlib
import html as html_mod
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

import requests

if sys.platform != "win32":
    import fcntl
else:
    import msvcrt

PROJECT = Path(os.environ.get("CELL_AI_PROJECT", str(Path(__file__).resolve().parent)))
DB_PATH = PROJECT / "papers.json"
EVIDENCE_DIR = Path(os.environ.get("CELL_AI_EVIDENCE_DIR", str(PROJECT / "evidence")))
LOCK_PATH = EVIDENCE_DIR / ".daily.lock"
sys.path.insert(0, str(PROJECT))
from gread_remote import collect_repository  # noqa: E402
from daily_site_update import update_site, mark_site_pending, run_logged  # noqa: E402
from tools.add_paper_figures import needs_figure_repair  # noqa: E402
ARXIV_QUERY = (
    "(cat:cs.CV OR cat:cs.AI OR cat:q-bio.QM OR cat:eess.IV) AND "
    "(all:cell OR all:microscopy OR all:histopathology OR all:cytology OR "
    "all:spatial transcriptomics)"
)
ARXIV_API = "https://export.arxiv.org/api/query"
FEED_INTERVAL = 3.2
FEED_BUDGET = 480
FEED_BACKOFF = (30, 60, 120, 180)
WINDOW_DAYS = 7
PAGE_SIZE = 500
ARXIV_RSS = "https://rss.arxiv.org/rss/cs.CV+cs.AI+q-bio.QM+eess.IV"
ID_RE = re.compile(r"^(\d{4}\.\d{4,5})(v\d+)?$")
GITHUB_RE = re.compile(
    r"https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.I
)
GITHUB_PAGES_RE = re.compile(
    r"https?://([A-Za-z0-9_.-]+)\.github\.io/([A-Za-z0-9_.-]+)", re.I
)
OFFICIAL_CODE_CONTEXT_RE = re.compile(
    r"(?:"
    r"(?:source\s+)?codes?(?:\s*(?:and|/)\s*[a-z0-9 _-]+)?\s+"
    r"(?:is|are|will\s+be|can\s+be|has\s+been)?\s*"
    r"(?:publicly\s+)?(?:available|released|provided|accessible|hosted|found)"
    r"|(?:our|the)\s+(?:official\s+)?(?:implementation|codebase|repository)\s+"
    r"(?:is|are|will\s+be|can\s+be)?\s*(?:publicly\s+)?(?:available|released|provided|hosted)"
    r"|implementation\s+(?:is|are|will\s+be|can\s+be)?\s*"
    r"(?:publicly\s+)?(?:available|released|provided|hosted)"
    r"|(?:algorithm|software|framework|pipeline|tool|model)\s+"
    r"(?:is|are)\s+(?:publicly\s+)?open[- ]source"
    r"|(?:github\s+)?link\s+to\s+(?:the\s+)?(?:source\s+)?code(?:/repository)?"
    r"|github\s+(?:link|repository)\s+(?:to|for)\s+(?:the\s+)?(?:code|implementation)"
    r"|implemented\s+as\s+part\s+of.{0,80}\bcode\s*base"
    r"|codes?\s*:"
    r")",
    re.I,
)
IGNORED_GITHUB_REPOSITORIES = {
    ("arxiv", "html_feedback"),
    ("arxiv", "arxiv"),
    # 论文页面里常见的第三方工具/构建依赖引用，并非论文自己的代码仓库。
    ("brucemiller", "latexml"),
    ("latexml", "latexml"),
}
POSITIVE = (
    "cell segmentation", "cell detection", "cell counting", "cell tracking",
    "microscopy", "microscopic", "histopathology", "cytology", "pathology image",
    "whole slide image", "nuclei segmentation", "nucleus segmentation",
    "spatial transcriptomics", "single-cell imaging", "biomedical image",
    "cell image", "tissue image", "organoid imaging",
    "medical image segmentation", "medical imaging", "computational pathology",
    "digital pathology", "gland segmentation",
)
NEGATIVE = (
    "cellular network", "wireless network", "base station", "solar cell",
    "fuel cell", "battery cell", "electrochemical cell", "cell-free massive mimo",
)


def run(command: list[str], timeout: int = 90) -> subprocess.CompletedProcess[str]:
    stage_logs = {
        "agent_explainers.py": "cron-explainers.log",
        "generate_index.py": "cron-index-build.log",
        "publish_cf_pages.sh": "cron-publish.log",
    }
    entrypoint = Path(command[1]).name if len(command) > 1 else ""
    if entrypoint in stage_logs:
        # generate_index 独立运行要抢 .daily.lock；daily 持锁调用时传标记跳过。
        env_extra = (
            {"CELL_AI_DAILY_LOCK_HELD": "1"} if entrypoint == "generate_index.py" else None
        )
        return run_logged(
            command, timeout, PROJECT / "logs" / stage_logs[entrypoint], env_extra=env_extra
        )
    if entrypoint in ("backfill_analysis.py", "jev_evaluator.py"):
        # daily 已持 .daily.lock：子进程靠标记跳过重复抢锁；
        # 独立运行时无此标记，必须自己抢同一把锁。
        env = {**os.environ, "CELL_AI_DAILY_LOCK_HELD": "1"}
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env)
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout)


EVIDENCE_KEEP = 30


def prune_evidence_snapshots() -> None:
    """运行证据快照按时间保留最近 EVIDENCE_KEEP 份，防止工作区无限增长。"""
    if not EVIDENCE_DIR.is_dir():
        return
    for prefix in ("papers-before-", "run-"):
        snapshots = sorted(
            (p for p in EVIDENCE_DIR.glob(f"{prefix}*.json") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
        )
        for stale in snapshots[:-EVIDENCE_KEEP]:
            try:
                stale.unlink()
            except OSError:
                pass


def index_build_command(python_executable: str) -> list[str]:
    """Build the public index and incrementally fill all page-facing caches."""
    return [
        python_executable,
        str(PROJECT / "generate_index.py"),
    ]


EXPLAINER_BATCH_SIZE = 10
EXPLAINER_CONCURRENCY = 10


def explainer_command(python_executable: str, limit: int | None = None) -> list[str]:
    """补齐图解页面或页面缺少的原图。

    每批最多 EXPLAINER_BATCH_SIZE 篇，并在一个批次内同时处理全部选中论文。
    """
    batch = EXPLAINER_BATCH_SIZE if limit is None else min(limit, EXPLAINER_BATCH_SIZE)
    return [
        python_executable,
        str(PROJECT / "tools" / "agent_explainers.py"),
        "--missing",
        "--concurrency",
        str(EXPLAINER_CONCURRENCY),
        "--limit",
        str(batch),
    ]


def missing_explainer_ids(project: Path) -> list[str]:
    """返回尚无图解或待补原图的相关论文编号。

    与 tools/agent_explainers.py --missing 共用原图检查，允许没有可用原图的论文。
    以本地页面为准，无需依赖 manifest。
    papers.json 缺失或损坏时抛出异常，由调用方处理。
    """
    db_path = project / "papers.json"
    explainers_dir = project / "explainers"
    figures_dir = project / "data" / "figures"
    papers = json.loads(db_path.read_text(encoding="utf-8")).get("database", [])
    return [
        paper["arxiv_id"]
        for paper in papers
        if paper.get("relevance") == "passed"
        and paper.get("arxiv_id")
        and (
            not (page := explainers_dir / f"{paper['arxiv_id']}.html").is_file()
            or needs_figure_repair(paper["arxiv_id"], page, figures_dir)
        )
    ]


def has_missing_explainers(project: Path) -> bool:
    """检查数据库中是否有已通过相关性过滤但尚未生成图解页的论文。

    papers.json 缺失或损坏时异常上抛，由 main 记入 evidence errors，
    不再静默跳过图解页补齐。
    """
    return bool(missing_explainer_ids(project))


def feed_retry_delay(status: int | None, attempt: int, retry_after: str | None, now: datetime) -> float | None:
    if status not in (None, 408, 429, 500, 502, 503, 504) or attempt >= len(FEED_BACKOFF):
        return None
    delay = FEED_BACKOFF[attempt]
    value = (retry_after or "").strip()
    if not value:
        return delay
    if value.isdecimal():
        return max(delay, int(value))
    return max(delay, (parsedate_to_datetime(value) - now).total_seconds())


class ArxivFeeds:
    """一轮日报的 Atom 分页、RSS 和公告核验共用请求间隔与时间限制。"""

    def __init__(self, evidence: dict):
        self.deadline = time.monotonic() + FEED_BUDGET
        self.next_request = 0.0
        self.warnings = evidence.setdefault("source_warnings", [])

    def read(self, url: str, timeout: int = 60) -> str:
        endpoint = url.partition("?")[0]
        attempt = 0
        while True:
            wait = self.next_request - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{endpoint}：arXiv 检索超过 {FEED_BUDGET} 秒")
            try:
                with requests.get(url, headers={"User-Agent": "cell-ai-research/1.0"},
                                  timeout=min(timeout, remaining), allow_redirects=False) as response:
                    status = response.status_code
                    if status == 200:
                        if not response.content.strip():
                            raise ValueError(f"{endpoint}：arXiv 返回空文档")
                        self.next_request = time.monotonic() + FEED_INTERVAL
                        return response.content.decode("utf-8")
                    reason = f"HTTP {status}"
                    retry_after = response.headers.get("Retry-After")
            except requests.exceptions.SSLError:
                raise
            except (requests.Timeout, requests.ConnectionError) as exc:
                status, retry_after, reason = None, None, type(exc).__name__

            delay = feed_retry_delay(status, attempt, retry_after, datetime.now(timezone.utc))
            message = f"{endpoint} 第 {attempt + 1} 次请求失败：{reason}"
            if delay is None:
                raise RuntimeError(message)
            if delay >= self.deadline - time.monotonic():
                raise TimeoutError(f"{message}，需等待 {delay:g} 秒，超过本轮检索剩余时间")
            self.warnings.append(f"{message}，等待 {delay:g} 秒后重试")
            self.next_request = time.monotonic() + delay
            attempt += 1


def fetch(url: str, timeout: int = 45) -> str:
    result = run(
        ["curl", "--fail", "--silent", "--show-error", "--location",
         "--retry", "2", "--retry-delay", "3", "--retry-max-time", "15",
         "--retry-all-errors",
         "--max-time", str(timeout), "--user-agent", "cell-ai-research/1.0", url],
        timeout=timeout + 10,
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout
    detail = clean_text(result.stderr) or f"curl exit {result.returncode}"
    raise RuntimeError(f"{url}: {detail[:300]}")


def clean_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", html_mod.unescape(value or "")).strip()


def _repository_matches_title(repo: str, paper_title: str) -> bool:
    def normalized(value: str) -> str:
        value = re.sub(r"\++", " plus ", value.lower())
        return re.sub(r"[^a-z0-9]+", "", value)

    repo_key = normalized(repo)
    title_key = normalized(paper_title)
    if len(repo_key) >= 5 and len(title_key) >= 5 and (repo_key in title_key or title_key in repo_key):
        return True
    title_head = re.split(r"[:,;]", paper_title, maxsplit=1)[0]
    words = re.findall(r"[A-Za-z0-9]+", title_head)
    acronym = "".join(word[0] for word in words if word).lower()
    return len(repo_key) >= 4 and len(acronym) >= 4 and repo_key == acronym


def official_github_candidates(body: str, paper_title: str = "") -> list[dict]:
    """Return only repositories explicitly presented as this paper's code.

    Papers routinely link datasets, pretrained denoisers, baselines and cited
    libraries.  Reachability proves that a repository exists; it does not prove
    that it implements the paper.  We therefore fail closed unless the nearby
    paper text contains an explicit code/implementation availability statement.
    """
    decoded = html_mod.unescape(body or "")
    # PDF-to-text and some arXiv HTML conversions insert whitespace directly
    # after the GitHub host slash ("github.com/ owner/repo").
    decoded = re.sub(r"(https?://github\.com/)\s+", r"\1", decoded, flags=re.I)
    candidates: list[dict] = []
    seen: set[str] = set()
    for match in GITHUB_RE.finditer(decoded):
        owner, repo = match.group(1), match.group(2).removesuffix(".git").rstrip(".,;:'\")]>}")
        if (owner.lower(), repo.lower()) in IGNORED_GITHUB_REPOSITORIES:
            continue
        url = f"https://github.com/{owner}/{repo}"
        if url.lower() in seen:
            continue
        seen.add(url.lower())

        # Check if match is inside a bibliography entry (ltx_bibitem)
        last_bib = decoded[:match.start()].lower().rfind("ltx_bibitem")
        if last_bib != -1:
            last_close = decoded[last_bib:match.start()].lower().rfind("</li")
            if last_close == -1:
                continue

        raw_context = decoded[max(0, match.start() - 420):min(len(decoded), match.end() + 120)]
        context = clean_text(re.sub(r"<[^>]+>", " ", raw_context))
        explicit_statement = bool(OFFICIAL_CODE_CONTEXT_RE.search(context))
        title_match = _repository_matches_title(repo, paper_title)
        if not explicit_statement and not title_match:
            continue
        candidates.append({
            "url": url,
            "provenance": "paper_code_statement",
            "context": context[-500:],
            "relation_signal": "explicit_code_statement" if explicit_statement else "paper_title_match",
        })
    for match in GITHUB_PAGES_RE.finditer(decoded):
        owner = match.group(1)
        repo = match.group(2).removesuffix(".git").rstrip(".,;:'\")]>}")
        if (owner.lower(), repo.lower()) in IGNORED_GITHUB_REPOSITORIES:
            continue
        url = f"https://github.com/{owner}/{repo}"
        if url.lower() in seen or not _repository_matches_title(repo, paper_title):
            continue

        # Check if Pages link is inside bibliography
        last_bib = decoded[:match.start()].lower().rfind("ltx_bibitem")
        if last_bib != -1 and decoded[last_bib:match.start()].lower().rfind("</li") == -1:
            continue

        raw_context = decoded[max(0, match.start() - 260):min(len(decoded), match.end() + 80)]
        context = clean_text(re.sub(r"<[^>]+>", " ", raw_context))
        if "project page" not in context.lower() and "code" not in context.lower():
            continue
        seen.add(url.lower())
        candidates.append({
            "url": url,
            "provenance": "paper_code_statement",
            "context": context[-500:],
            "relation_signal": "paper_project_page",
        })
    return candidates


def parse_date(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("arXiv 提交时间缺少时区")
    return stamp.astimezone(timezone.utc)


def parse_feed(xml_text: str) -> list[dict]:
    return atom_entries(ET.fromstring(xml_text))


def atom_entries(root: ET.Element) -> list[dict]:
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries: list[dict] = []
    for node in root.findall("a:entry", ns):
        raw_id = clean_text(node.findtext("a:id", default="", namespaces=ns)).rstrip("/").split("/")[-1]
        match = ID_RE.fullmatch(raw_id)
        if not match:
            continue
        categories = [item.attrib.get("term", "") for item in node.findall("a:category", ns)]
        entries.append({
            "arxiv_id": raw_id,
            "base_id": match.group(1),
            "title": clean_text(node.findtext("a:title", default="", namespaces=ns)),
            "abstract": clean_text(node.findtext("a:summary", default="", namespaces=ns)),
            "published": clean_text(node.findtext("a:published", default="", namespaces=ns)),
            "updated": clean_text(node.findtext("a:updated", default="", namespaces=ns)),
            "authors": [clean_text(a.findtext("a:name", default="", namespaces=ns)) for a in node.findall("a:author", ns)],
            "categories": [c for c in categories if c],
        })
    return entries


def parse_rss(xml_text: str) -> list[dict]:
    """RSS 只提供候选论文。公告可能来自修订或跨分类收录。"""
    root = ET.fromstring(xml_text)
    if root.find('channel') is None:
        raise ValueError('arXiv RSS 缺少频道')
    entries: list[dict] = []
    for node in root.findall("./channel/item"):
        link = clean_text(node.findtext("link", default="")).rstrip("/")
        raw_id = link.split("/")[-1]
        match = ID_RE.fullmatch(raw_id)
        if not match:
            continue
        raw_description = html_mod.unescape(node.findtext("description", default=""))
        description = clean_text(re.sub(r"<[^>]+>", " ", raw_description))
        description = re.sub(r"^arXiv:\S+\s+(?:Announce Type:\s*\S+\s+)?Abstract:\s*", "", description, flags=re.I)
        entries.append({
            "base_id": match.group(1),
            "announce_type": clean_text(node.findtext("{http://arxiv.org/schemas/atom}announce_type")),
            "announced_date": parsedate_to_datetime(node.findtext("pubDate", default="")).date().isoformat(),
            "title": clean_text(node.findtext("title", default="")),
            "abstract": description,
        })
    return entries


def verified_id_entries(ids: list[str], xml_text: str) -> list[dict]:
    entries = parse_feed(xml_text)
    by_id = {entry["base_id"]: entry for entry in entries}
    if len(by_id) != len(entries) or len(ids) != len(by_id) or set(ids) != by_id.keys():
        raise ValueError(f"arXiv 返回的论文编号不匹配或重复：{sorted(set(ids) ^ by_id.keys())}")
    for entry in entries:
        if parse_date(entry["published"]) > parse_date(entry["updated"]):
            raise ValueError(f"arXiv 提交时间无效：{entry['arxiv_id']}")
    return [by_id[pid] for pid in ids]


def submission_url(now: datetime, start: int) -> str:
    end = now.astimezone(timezone.utc)
    begin = end - timedelta(days=WINDOW_DAYS)
    query = f"{ARXIV_QUERY} AND submittedDate:[{begin:%Y%m%d%H%M} TO {end:%Y%m%d%H%M}]"
    return (f"{ARXIV_API}?search_query={quote(query, safe=':()')}&start={start}"
            f"&max_results={PAGE_SIZE}&sortBy=submittedDate&sortOrder=descending")


def missing_announcements(candidates: list[dict], entries: list[dict]) -> list[str]:
    seen = {entry['base_id'] for entry in entries}
    return list(dict.fromkeys(
        c['base_id'] for c in candidates if c['announce_type'] in {'new', 'cross'}
        and c['base_id'] not in seen and relevant(c)[0]
    ))


def query_page(xml_text: str, start: int) -> tuple[list[dict], int]:
    root = ET.fromstring(xml_text)
    total = int(root.findtext('{*}totalResults', default='-1'))
    entries = atom_entries(root)
    if (int(root.findtext('{*}startIndex', default='-1')) != start or total < start
            or len(entries) != min(PAGE_SIZE, total - start)):
        raise ValueError(f'arXiv 查询结果不完整：起点 {start}，返回 {len(entries)} 条，总计 {total} 条')
    return entries, total


def fetch_recent_entries(evidence: dict) -> list[dict]:
    """按首次提交时间完整查询七天，逐批核实当日公告中尚未出现的编号。"""
    now = parse_date(evidence['started_at']) if 'started_at' in evidence else datetime.now(timezone.utc)
    evidence['source_mode'] = 'atom_window_and_rss'
    evidence['api_url'] = submission_url(now, 0)
    feeds = ArxivFeeds(evidence)
    entries, total = query_page(feeds.read(evidence['api_url']), 0)
    evidence['atom_count'] = total
    while len(entries) < total:
        start = len(entries)
        page, count = query_page(feeds.read(submission_url(now, start)), start)
        if count != total:
            raise ValueError('arXiv 分页查询期间结果总数变化')
        entries.extend(page)
    if len({row['base_id'] for row in entries}) != total:
        raise ValueError('arXiv 分页结果出现重复论文')

    candidates = parse_rss(feeds.read(ARXIV_RSS, timeout=45))
    evidence["rss_count"] = len(candidates)
    ids = missing_announcements(candidates, entries)
    evidence['rss_checked_ids'] = ids
    evidence['rss_added_ids'] = []
    for start in range(0, len(ids), 80):
        batch = ids[start:start + 80]
        # 交集查询保留原有分类与关键词条件，未命中的公告不进入候选。
        url = f"{ARXIV_API}?search_query={quote(ARXIV_QUERY, safe=':()')}&id_list={','.join(batch)}&max_results={len(batch)}"
        extra, _ = query_page(feeds.read(url), 0)
        found = [row['base_id'] for row in extra]
        if len(set(found)) != len(found) or not set(found).issubset(batch):
            raise ValueError('arXiv 公告查询返回了重复或未请求的编号')
        evidence['rss_added_ids'].extend(found)
        entries.extend(extra)
    announced = {c['base_id']: c['announced_date'] for c in candidates if c['announce_type'] in {'new', 'cross'}}
    for entry in entries:
        if parse_date(entry['published']) > parse_date(entry['updated']):
            raise ValueError(f"arXiv 提交时间无效：{entry['arxiv_id']}")
        if entry['base_id'] in announced:
            entry['announced_date'] = announced[entry['base_id']]
    return entries


def relevant(entry: dict) -> tuple[bool, str]:
    text = f"{entry['title']} {entry['abstract']}".lower()
    if any(term in text for term in NEGATIVE):
        return False, "negative-domain keyword"
    if any(term in text for term in POSITIVE):
        return True, "matched cell-imaging keyword"
    return False, "no cell-imaging keyword"


def task_types(entry: dict) -> list[str]:
    text = f"{entry['title']} {entry['abstract']}".lower()
    mapping = {
        "segmentation": ("segment", "mask"),
        "detection": ("detect", "localiz"),
        "tracking": ("track",),
        "classification": ("classif", "phenotyp"),
        "reconstruction": ("reconstruct", "super-resolution", "restoration"),
        "histopathology": ("histopath", "whole slide", "pathology"),
        "spatial_transcriptomics": ("spatial transcript",),
    }
    found = [name for name, words in mapping.items() if any(word in text for word in words)]
    return found or ["cell_imaging"]


def discover_github_from_paper(
    arxiv_id: str,
    evidence: dict,
    paper_title: str = "",
    paper_abstract: str = "",
) -> dict:
    """Resolve paper-repository provenance without touching the repository."""
    clean_id = re.sub(r"v\d+$", "", arxiv_id)
    if not ID_RE.fullmatch(clean_id) and not ID_RE.fullmatch(arxiv_id):
        raise ValueError(f"Unsafe or invalid arXiv identifier: {arxiv_id}")

    pages = [f"https://arxiv.org/html/{arxiv_id}", f"https://arxiv.org/abs/{arxiv_id}"]
    body = ""
    source_url = ""
    for page in pages:
        try:
            candidate = fetch(page)
            if candidate and "No HTML for" not in candidate:
                body = candidate
                source_url = page
                break
        except Exception as exc:
            evidence["page_errors"].append({"arxiv_id": arxiv_id, "url": page, "error": str(exc)[:300]})
    if not body:
        context_dir = (PROJECT / "data" / "paper_context").resolve()
        context_path = (context_dir / f"{clean_id}.txt").resolve()
        if not context_path.is_relative_to(context_dir):
            raise ValueError(f"Directory traversal detected in paper context path: {arxiv_id}")
        try:
            body = context_path.read_text(encoding="utf-8")
            source_url = str(context_path)
        except OSError:
            body = ""
    if not body:
        return {
            "status": "error",
            "has_code": False,
            "url": "",
            "analysis_source": "gread",
            "provenance_status": "source_unavailable",
            "stars": 0,
            "framework": "",
            "commit_hash": "",
        }
    # LaTeXML can degrade a real \href into plain ``here`` text (or an
    # ``ltx_ref_self`` span) in the arXiv HTML.  The verified Atom/RSS abstract
    # often still carries the canonical URL, so scan both representations.
    # The same explicit-code-statement filter continues to reject unrelated
    # dependency and bibliography links.
    discovery_text = "\n".join(part for part in (body, paper_abstract) if part)
    candidates = official_github_candidates(discovery_text, paper_title=paper_title)
    if candidates:
        candidate = candidates[0]
        return {
            "status": "done",
            "has_code": False,
            "url": candidate["url"],
            "analysis_source": "gread",
            "provenance": candidate["provenance"],
            "provenance_status": "verified",
            "provenance_context": candidate["context"],
            "relation_signal": candidate["relation_signal"],
            "provenance_source": source_url,
            "stars": 0,
            "framework": "",
            "commit_hash": "",
        }
    return {
        "status": "done",
        "has_code": False,
        "url": "",
        "analysis_source": "gread",
        "provenance_status": "no_paper_code_statement",
        "stars": 0,
        "framework": "",
        "commit_hash": "",
    }


def verify_github_from_paper(
    arxiv_id: str,
    evidence: dict,
    paper_title: str = "",
    paper_abstract: str = "",
) -> dict:
    discovered = discover_github_from_paper(
        arxiv_id,
        evidence,
        paper_title=paper_title,
        paper_abstract=paper_abstract,
    )
    url = discovered.get("url")
    if not url:
        return discovered
    try:
        result = run(["git", "ls-remote", "--exit-code", url, "HEAD"], timeout=35)
        valid = result.returncode == 0 and bool(result.stdout.strip())
        error = "" if valid else clean_text(result.stderr)[:300]
    except Exception as exc:
        valid, error = False, str(exc)[:300]
    evidence["github_checks"].append({
        "url": url,
        "source": discovered.get("provenance_source", ""),
        "valid": valid,
        "error": error,
        "provenance": discovered.get("provenance"),
        "context": discovered.get("provenance_context", ""),
    })
    if valid:
        discovered["has_code"] = True
        return discovered
    discovered.update({
        "status": "done",
        "has_code": False,
        "url": "",
        "provenance_status": "repository_unavailable",
    })
    return discovered


def revalidate_unprovenanced_repositories(database: list[dict], evidence: dict) -> int:
    """Migrate legacy first-link records to evidence-backed repository links."""
    repaired = 0
    for paper in database:
        status = paper.get("status")
        if not isinstance(status, dict):
            continue
        old = status.get("github")
        if not isinstance(old, dict) or not old.get("url"):
            continue
        if old.get("provenance") in {"paper_code_statement", "paper_identity_match", "manual_verified"}:
            continue
        arxiv_id = str(paper.get("arxiv_id") or "").strip()
        clean_id = re.sub(r"v\d+$", "", arxiv_id)
        if not ID_RE.fullmatch(clean_id) and not ID_RE.fullmatch(arxiv_id):
            evidence.setdefault("page_errors", []).append({
                "arxiv_id": arxiv_id,
                "url": str(old.get("url") or ""),
                "error": f"Invalid or non-arXiv identifier: {arxiv_id!r}",
            })
            continue
        try:
            fresh = discover_github_from_paper(
                arxiv_id,
                evidence,
                paper_title=str(paper.get("title") or ""),
                paper_abstract=str(paper.get("abstract") or paper.get("abstract_summary") or ""),
            )
        except ValueError as exc:
            evidence.setdefault("page_errors", []).append({
                "arxiv_id": arxiv_id,
                "url": str(old.get("url") or ""),
                "error": str(exc),
            })
            continue
        if fresh.get("provenance_status") == "source_unavailable":
            continue

        old_url = str(old.get("url") or "").lower().rstrip("/")
        fresh_url = str(fresh.get("url") or "").lower().rstrip("/")
        if old_url and old_url == fresh_url:
            # Preserve the gread-derived implementation verdict; page
            # provenance and repository implementation are separate facts.
            for key in ("provenance", "provenance_status", "provenance_context", "relation_signal"):
                old[key] = fresh.get(key)
            repaired += 1
            continue

        old_match = GITHUB_RE.fullmatch(str(old.get("url") or "").rstrip("/"))
        paper_title = str(paper.get("title") or "").strip()
        if not fresh_url and old_match and paper_title and _repository_matches_title(old_match.group(2), paper_title):
            old["provenance"] = "paper_identity_match"
            old["provenance_status"] = "verified"
            old["relation_signal"] = "paper_identity_match"
            repaired += 1
            continue

        if fresh_url:
            # Link repair must stay atomic and lightweight.  A changed
            # repository is queued for a later gread pass instead of making a
            # full remote source collection part of this migration transaction.
            fresh["repository_found"] = True
            fresh["repository_kind"] = "unknown"
            fresh["has_code"] = False
            status["github"] = fresh
            status["code_analysis"] = "pending"
            paper["has_code"] = False
            paper["code_analysis"] = {}
            paper["error_reason"] = None
            repaired += 1
            continue

        status["github"] = fresh
        status["code_analysis"] = "skipped"
        paper["has_code"] = False
        paper["code_analysis"] = {}
        if str(paper.get("error_reason") or "").startswith("gread remote analysis failed"):
            paper["error_reason"] = None
        repaired += 1
    return repaired


def sanitize_ignored_repositories(database: list[dict]) -> int:
    """Remove generic arXiv site repositories previously mistaken for paper code."""
    repaired = 0
    for paper in database:
        status = paper.get("status")
        if not isinstance(status, dict):
            continue
        github = status.get("github")
        if not isinstance(github, dict):
            continue
        match = GITHUB_RE.match(str(github.get("url") or ""))
        if not match or (match.group(1).lower(), match.group(2).lower()) not in IGNORED_GITHUB_REPOSITORIES:
            continue
        status["github"] = {
            "status": "done",
            "has_code": False,
            "url": "",
            "analysis_source": "gread",
            "stars": 0,
            "framework": "",
            "commit_hash": "",
        }
        status["code_analysis"] = "skipped"
        paper["has_code"] = False
        paper["code_analysis"] = {}
        if str(paper.get("error_reason") or "").startswith("gread remote analysis failed"):
            paper["error_reason"] = None
        repaired += 1
    return repaired


def remote_code_analysis(github: dict, arxiv_id: str, evidence: dict) -> tuple[dict | None, str | None]:
    if not github.get("has_code") or not github.get("url"):
        return None, None
    clean_id = re.sub(r"v\d+$", "", arxiv_id)
    if not ID_RE.fullmatch(clean_id) and not ID_RE.fullmatch(arxiv_id):
        raise ValueError(f"Unsafe or invalid arXiv identifier: {arxiv_id}")
    results_dir = (PROJECT / "results").resolve()
    output_path = (results_dir / f"{arxiv_id}_gread.json").resolve()
    if not output_path.is_relative_to(results_dir):
        raise ValueError(f"Directory traversal detected in gread results path: {arxiv_id}")
    try:
        data = collect_repository(github["url"])
        atomic_json(output_path, data)
        evidence["gread_analyses"].append({
            "arxiv_id": arxiv_id,
            "repository": data.get("repository"),
            "output": str(output_path),
            "status": "done",
        })
        return {
            "status": "done",
            "source": "gread",
            "analysis_depth": data.get("analysis_depth", "multi_pass_static"),
            "repository": data.get("repository", ""),
            "repository_url": data.get("repository_url", github["url"]),
            "analyzed_at": data.get("collected_at"),
            "architecture": data.get("overview", "")[:6000],
            "project_structure": data.get("tree", "")[:12000],
            "key_files": data.get("key_files", []),
            "source_coverage": data.get("coverage", {}),
            "has_implementation": bool(data.get("coverage", {}).get("has_implementation")),
            "repository_kind": data.get("coverage", {}).get("repository_kind", "unknown"),
            "result_file": str(output_path.relative_to(PROJECT)),
        }, None
    except Exception as exc:
        error = f"gread remote analysis failed: {str(exc)[:500]}"
        evidence["gread_analyses"].append({
            "arxiv_id": arxiv_id,
            "repository_url": github.get("url"),
            "status": "error",
            "error": error,
        })
        return None, error


def make_record(entry: dict, github: dict, now: datetime, code_analysis: dict | None, code_error: str | None) -> dict:
    github = dict(github)
    if code_analysis:
        github["repository_found"] = True
        github["repository_kind"] = code_analysis.get("repository_kind", "unknown")
        # A valid GitHub URL with only README/metadata is not published code.
        github["has_code"] = bool(code_analysis.get("has_implementation"))
    code_status = (
        "done" if code_analysis and github.get("has_code")
        else "error" if code_error
        else "skipped"
    )
    return {
        "arxiv_id": entry["arxiv_id"],
        "title": entry["title"],
        "published_date": parse_date(entry["published"]).date().isoformat(),
        **({'announced_date': entry['announced_date']} if 'announced_date' in entry else {}),
        "authors": entry["authors"],
        "categories": entry["categories"],
        "task_type": task_types(entry),
        "relevance": "passed",
        "research_score": None,
        "engineering_score": None,
        "priority": None,
        "bonus": [],
        "status": {
            "discovery": "done",
            "relevance_analysis": "done",
            "github": github,
            "task_analysis": "pending",
            "code_analysis": code_status,
            "algorithm_analysis": "pending",
            "critic_analysis": "pending",
            "reproduction": {"level": "not_started", "blocker": None, "estimated_effort_days": None, "hardware": "", "started_at": None, "elapsed_seconds": None},
            "github_search": "done",
            "html": "done",
        },
        "abstract_summary": entry["abstract"],
        "has_code": bool(github.get("has_code")),
        "code_analysis": code_analysis or {},
        "discovered_at": now.isoformat().replace("+00:00", "Z"),
        "analyzed_at": None,
        "error_reason": code_error,
        "provenance": {
            "source": entry.get("source_url") or f"https://export.arxiv.org/api/query?id_list={entry['base_id']}",
            "verified_at": now.isoformat().replace("+00:00", "Z"),
            "verification": "arxiv_atom_exact_id_and_title",
        },
    }


def atomic_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def render_report(evidence: dict, added: list[dict]) -> str:
    repaired = evidence.get("sanitized_github_links", 0)
    if not added and not repaired and not evidence["errors"] and not evidence.get("site_updated"):
        return "[SILENT]"
    date = evidence["run_date"]
    if not added:
        lines = [
            f"# Cell AI Research Daily · {date}",
            "- 新增论文：0 篇",
            f"- 修复错误代码链接：{repaired} 条",
            f"- 网页索引：{evidence['index_status']}",
            f"- Cloudflare 发布：{evidence.get('publish_status', '未执行')}",
            f"- 证据文件：{evidence['evidence_path']}",
        ]

        if evidence["errors"]:
            lines.append("- 错误：" + "; ".join(evidence["errors"][:3]))
        return "\n".join(lines)
    lines = [
        f"# Cell AI Research Daily · {date}",
        f"- 新增论文：{len(added)} 篇（均已通过 arXiv 元数据校验）",
        f"- 修复错误代码链接：{repaired} 条",
        f"- gread 远程代码分析：{sum(1 for item in evidence['gread_analyses'] if item['status'] == 'done')} 个仓库",
        f"- 网页索引：{evidence['index_status']}",
        f"- Cloudflare 发布：{evidence.get('publish_status', '未执行')}",
        f"- 证据文件：{evidence['evidence_path']}",
        "",
        "新增论文详情",
    ]
    for index, paper in enumerate(added, 1):
        repo = paper["status"]["github"]["url"] or "未在论文页面发现可验证仓库"
        abstract = paper["abstract_summary"]
        if len(abstract) > 360:
            abstract = abstract[:357].rstrip() + "..."
        lines.extend([
            "",
            f"{index}. arXiv:{paper['arxiv_id']} ({paper['published_date']})",
            f"标题：{paper['title']}",
            f"摘要（arXiv 原文）：{abstract}",
            f"官方代码：{repo}",
        ])
    if evidence["errors"]:
        lines.extend(["", "错误与待处理：" + "; ".join(evidence["errors"][:3])])
    return "\n".join(lines)


def main() -> int:
    now = datetime.now(timezone.utc)
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    prune_evidence_snapshots()
    with LOCK_PATH.open("a+", encoding="utf-8") as lock:
        if sys.platform != "win32":
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, OSError):
                print("[SILENT]")
                return 0
        else:
            try:
                lock.seek(0)
                if lock.tell() == 0 and lock.read(1) == "":
                    lock.write(" ")
                    lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                print("[SILENT]")
                return 0

        stamp = now.strftime("%Y%m%dT%H%M%SZ")
        evidence_path = EVIDENCE_DIR / f"run-{stamp}.json"
        evidence = {
            "run_date": now.astimezone().date().isoformat(),
            "started_at": now.isoformat(),
            "query": ARXIV_QUERY,
            "api_url": submission_url(now, 0),
            "rss_url": ARXIV_RSS,
            "source_mode": "pending",
            "source_warnings": [],
            "window_days": WINDOW_DAYS,
            "fetched": 0,
            "eligible": [],
            "rejected": [],
            "github_checks": [],
            "gread_analyses": [],
            "page_errors": [],
            "added_ids": [],
            "errors": [],
            "sanitized_github_links": 0,
            "index_status": "未执行",
            "evidence_path": str(evidence_path),
        }
        added: list[dict] = []
        try:
            entries = fetch_recent_entries(evidence)
            evidence["fetched"] = len(entries)
            cutoff = now - timedelta(days=WINDOW_DAYS)
            eligible: list[dict] = []
            for entry in entries:
                try:
                    published = parse_date(entry["published"])
                except Exception:
                    evidence["rejected"].append({"arxiv_id": entry["arxiv_id"], "reason": "invalid published timestamp"})
                    continue
                if published < cutoff or published > now + timedelta(days=1):
                    evidence["rejected"].append({"arxiv_id": entry["arxiv_id"], "reason": "outside 7-day published window"})
                    continue
                accepted, reason = relevant(entry)
                if not accepted:
                    evidence["rejected"].append({"arxiv_id": entry["arxiv_id"], "reason": reason})
                    continue
                eligible.append(entry)
                evidence["eligible"].append(entry["arxiv_id"])

            with DB_PATH.open("r", encoding="utf-8") as handle:
                database_doc = json.load(handle)
            database = database_doc.get("database")
            if not isinstance(database, list):
                raise RuntimeError("papers.json 缺少 database 数组")
            evidence["sanitized_github_links"] = sanitize_ignored_repositories(database)
            evidence["sanitized_github_links"] += revalidate_unprovenanced_repositories(database, evidence)
            existing = {ID_RE.fullmatch(str(item.get("arxiv_id", ""))).group(1) for item in database if ID_RE.fullmatch(str(item.get("arxiv_id", "")))}

            for entry in eligible:
                if entry["base_id"] in existing:
                    continue
                github = verify_github_from_paper(
                    entry["arxiv_id"],
                    evidence,
                    paper_title=entry["title"],
                    paper_abstract=entry["abstract"],
                )
                code_analysis, code_error = remote_code_analysis(github, entry["arxiv_id"], evidence)
                record = make_record(entry, github, now, code_analysis, code_error)
                database.append(record)
                added.append(record)
                existing.add(entry["base_id"])
                evidence["added_ids"].append(entry["arxiv_id"])

            if added or evidence["sanitized_github_links"]:
                backup = EVIDENCE_DIR / f"papers-before-{stamp}.json"
                shutil.copy2(DB_PATH, backup)
                mark_site_pending(EVIDENCE_DIR / ".site-update-pending.json")
                atomic_json(DB_PATH, database_doc)
            # 静默回填：把 results/*.json 里已完成的 task/algorithm/critic 分析
            # 结果合并回 papers.json 状态（不触发 LLM），供索引展示"已完成"。
            before_backfill = hashlib.sha256(DB_PATH.read_bytes()).hexdigest()
            backfill_timeout = False
            backfill = None
            try:
                backfill = run([
                    sys.executable, str(PROJECT / "backfill_analysis.py"),
                    "--silent-only",
                ], timeout=90)
            except subprocess.TimeoutExpired:
                backfill_timeout = True
            finally:
                backfill_changed = before_backfill != hashlib.sha256(DB_PATH.read_bytes()).hexdigest()
                if backfill_changed:
                    mark_site_pending(EVIDENCE_DIR / ".site-update-pending.json")
            if backfill_timeout or backfill is None:
                evidence["errors"].append("backfill_analysis.py: timed out after 90s")
            elif backfill.returncode == 0:
                evidence["analysis_backfilled"] = True
            else:
                evidence["errors"].append("backfill_analysis.py: " + clean_text(backfill.stderr or backfill.stdout)[:500])

            # Jev 增量决策评分
            before_jev = hashlib.sha256(DB_PATH.read_bytes()).hexdigest()
            jev_changed = False
            try:
                jev_res = run([
                    sys.executable, str(PROJECT / "jev_evaluator.py"),
                ], timeout=180)
                if jev_res.returncode == 0:
                    evidence["jev_evaluated"] = True
                else:
                    evidence["errors"].append("jev_evaluator.py: " + clean_text(jev_res.stderr or jev_res.stdout)[:500])
            except subprocess.TimeoutExpired:
                evidence["errors"].append("jev_evaluator.py: timed out after 180s")
            finally:
                jev_changed = before_jev != hashlib.sha256(DB_PATH.read_bytes()).hexdigest()
                if jev_changed:
                    mark_site_pending(EVIDENCE_DIR / ".site-update-pending.json")

            missing_explainer_ids_now = missing_explainer_ids(PROJECT)
            update_site(
                evidence, bool(added or evidence["sanitized_github_links"] or backfill_changed or jev_changed or missing_explainer_ids_now),
                PROJECT, EVIDENCE_DIR / ".site-update-pending.json", run,
                index_build_command(sys.executable),
                explainer_command=explainer_command(sys.executable, limit=len(missing_explainer_ids_now)),
            )
        except Exception as exc:
            evidence["errors"].append(f"{type(exc).__name__}: {str(exc)[:500]}")
        finally:
            evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
            atomic_json(evidence_path, evidence)

        print(render_report(evidence, added))
        return 1 if evidence["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
