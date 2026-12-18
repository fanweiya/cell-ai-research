"""生成图解目录页 explainers/index.html：从已生成的页面里读出标题、主题与日期。"""

from __future__ import annotations

import html
import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from bs4 import BeautifulSoup, SoupStrainer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools.publications import explainer_key, homepage_catalog, publication_links  # noqa: E402

EXPLAINERS = ROOT / "explainers"
OUT = EXPLAINERS / "index.html"

H1 = re.compile(r"<h1>(.*?)</h1>", re.S)
EYEBROW = re.compile(r'class="(?:ve-)?eyebrow">(.*?)</(?:p|div)>', re.S)
LEAD = re.compile(r'<p class="lead">(.*?)</p>', re.S)
TAGS = re.compile(r"<[^>]+>")
ARXIV_PAPER = re.compile(r"^https://arxiv\.org/(?:abs|html|pdf)/(\d{4}\.\d{4,5}(?:v\d+)?)$")

PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>图解目录 · 细胞与 AI 论文索引</title>
<style>
:root{{--ink:#1b1d22;--muted:#5d6470;--line:#e3e6ec;--paper:#fbfbf9;--surface:#fff;--accent:#2c4cd0;--chip:#eef2ff}}
*{{box-sizing:border-box}}
[hidden]{{display:none !important}}
body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.65 "Noto Sans SC","Source Han Sans SC","PingFang SC","Microsoft YaHei",sans-serif}}
header{{padding:40px 24px 12px;max-width:1080px;margin:0 auto}}
.crumb{{font-size:13px;letter-spacing:.04em}}
.crumb a{{color:var(--accent)}}
:focus-visible{{outline:2px solid var(--accent);outline-offset:3px}}
h1{{font:600 34px/1.3 "Noto Serif SC","Songti SC",serif;margin:10px 0 6px}}
.count{{color:var(--muted);font-size:14px}}
.tools{{max-width:1080px;margin:18px auto 0;padding:0 24px;display:flex;flex-wrap:wrap;gap:10px;align-items:center}}
input[type=search]{{flex:1 1 260px;min-width:0;width:100%;padding:10px 14px;border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--ink);font-size:16px}}
.views{{display:flex;gap:3px;border:1px solid var(--line);background:var(--surface);border-radius:10px;padding:3px}}
.views button{{display:flex;flex:1;align-items:center;justify-content:center;gap:6px;border:0;border-radius:7px;padding:0 14px;min-height:36px;background:transparent;color:var(--muted);font-size:14px;cursor:pointer}}
.views button[aria-pressed=true]{{background:var(--chip);color:var(--accent);font-weight:600}}
.views svg{{width:16px;height:16px;fill:currentColor}}
.chips{{max-width:1080px;margin:12px auto 0;padding:0 24px;display:flex;flex-wrap:wrap;gap:8px}}
.chip{{border:1px solid var(--line);background:var(--surface);color:var(--ink);border-radius:999px;padding:5px 12px;font-size:13px;cursor:pointer}}
.chip.active{{background:var(--chip);border-color:#c7d2fe;color:var(--accent);font-weight:600}}
main{{max-width:1080px;margin:20px auto 64px;padding:0 24px}}
a.card{{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 16px;padding:13px 12px;text-decoration:none;color:inherit;overflow-wrap:anywhere}}
a.card h2,a.card p{{grid-column:1/-1;margin:0}}
a.card h2{{font:600 17px/1.5 "Noto Serif SC","Songti SC",serif}}
a.card p{{font-size:14px;color:var(--muted)}}
.meta,time{{font-size:13px;color:var(--muted)}}
time{{font-variant-numeric:tabular-nums;white-space:nowrap}}
[data-view=list] .card{{border-bottom:1px solid var(--line)}}
[data-view=list] .card:first-child{{border-top:1px solid var(--line)}}
[data-view=list] .card:hover{{background:var(--chip)}}
[data-view=grid]{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(300px,100%),1fr));gap:14px}}
[data-view=grid] .card{{grid-template-rows:auto 1fr auto;padding:16px 18px;gap:10px;border:1px solid var(--line);border-radius:14px;background:var(--surface)}}
[data-view=grid] .card:hover{{border-color:var(--accent)}}
a.card:hover h2{{color:var(--accent)}}
.empty{{grid-column:1/-1;color:var(--muted);text-align:center;margin:24px auto}}
@media (max-width:540px){{
 header,.tools,.chips,main{{padding-inline:16px}}
 header{{padding-top:22px}}
 .views{{width:100%}}
 .views button{{min-height:40px}}
 [data-view=list] .card{{padding:12px 0;column-gap:8px}}
}}
@media (prefers-color-scheme: dark){{
 :root{{--ink:#e8e9ee;--muted:#b5bbca;--line:#343944;--paper:#15171b;--surface:#1b1e24;--chip:#222f52;--accent:#afc4ff;color-scheme:dark}}
}}
</style>
</head>
<body>
<header>
  <div class="crumb"><a href="../index.html">← 返回论文索引</a></div>
  <h1>图解目录</h1>
  <p class="count" role="status">显示 <span id="shown">{count}</span> / {count} 篇 · 按论文首次提交日期排序</p>
</header>
<div class="tools">
  <input id="q" type="search" placeholder="搜索标题、主题或日期" aria-label="搜索图解">
  <div class="views" role="group" aria-label="目录视图">
    <button type="button" data-mode="list" aria-controls="list" aria-pressed="true"><svg aria-hidden="true" viewBox="0 0 16 16"><path d="M0 2h2v2H0zM4 2h12v2H4zM0 7h2v2H0zM4 7h12v2H4zM0 12h2v2H0zM4 12h12v2H4z"/></svg>列表</button>
    <button type="button" data-mode="grid" aria-controls="list" aria-pressed="false"><svg aria-hidden="true" viewBox="0 0 16 16"><path d="M1 1h6v6H1zM9 1h6v6H9zM1 9h6v6H1zM9 9h6v6H9z"/></svg>网格</button>
  </div>
</div>
<div class="chips" id="chips">
  <button class="chip active" data-topic="">全部</button>
{chips}
</div>
<main id="list" data-view="list">
{cards}
  <p class="empty" id="empty" hidden>没有匹配的图解，换个词试试。</p>
</main>
<script>
const q = document.getElementById('q');
const chips = document.getElementById('chips');
const cards = Array.from(document.querySelectorAll('a.card'));
const shown = document.getElementById('shown');
const empty = document.getElementById('empty');
const list = document.getElementById('list');
const views = document.querySelectorAll('.views button');
const viewKey = 'cell-ai-explainer-view';
const canRemember = location.origin !== 'null';
function setView(mode) {{
  list.dataset.view = mode;
  views.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.mode === mode)));
}}
let topic = '';
let keyword = '';
function apply() {{
  let n = 0;
  for (const card of cards) {{
    const okTopic = !topic || card.dataset.topic.split('|').includes(topic);
    const okWord = !keyword || card.dataset.text.includes(keyword);
    const show = okTopic && okWord;
    card.hidden = !show;
    if (show) n += 1;
  }}
  shown.textContent = n;
  empty.hidden = n !== 0;
}}
q.addEventListener('input', () => {{ keyword = q.value.trim().toLowerCase(); apply(); }});
chips.addEventListener('click', (event) => {{
  const btn = event.target.closest('.chip');
  if (!btn) return;
  topic = btn.dataset.topic;
  chips.querySelectorAll('.chip').forEach((c) => c.classList.toggle('active', c === btn));
  apply();
}});
views.forEach(btn => btn.addEventListener('click', () => {{
  setView(btn.dataset.mode);
  if (canRemember) localStorage.setItem(viewKey, btn.dataset.mode);
}}));
if (canRemember && localStorage.getItem(viewKey) === 'grid') setView('grid');
</script>
</body>
</html>
"""

CARD = """<a class="card" href="{pid}.html" data-topic="{topics}" data-text="{text}">
<h2>{headline}</h2>
<p>{lead}</p>
<div class="meta">{topic_label} · {chars} 字</div>
<time datetime="{day}">{day}</time>
</a>"""


def clean(text: str) -> str:
    text = TAGS.sub("", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def with_published_date(source: str, day: str) -> str:
    date.fromisoformat(day + {4: '-01-01', 7: '-01'}.get(len(day), ''))
    header = EYEBROW.search(source)
    if not header:
        raise ValueError("图解页缺少日期栏")
    old = header.group(1).rsplit("·", 1)[-1].strip()
    if old == day:
        return source
    datetime.fromisoformat(old.replace("Z", "+00:00") + {4: '-01-01', 7: '-01'}.get(len(old), ''))
    start = header.start(1) + header.group(1).rindex(old)
    return source[:start] + day + source[start + len(old):]


def html_availability(cache: dict) -> dict[str, bool]:
    return {pid: item["html_available"] for pid, item in cache.items()}


def cached_availability() -> dict[str, bool]:
    path = ROOT / "data" / "arxiv_link_status.json"
    return html_availability(json.loads(path.read_text(encoding="utf-8")))


def with_fulltext_link(source: str, status: dict[str, bool], pid: str | None = None) -> str:
    header = BeautifulSoup(source, "html.parser", parse_only=SoupStrainer("header"))
    link = header.find("a", href=ARXIV_PAPER)
    if link is None:
        return source
    href = str(link["href"])
    paper_id = href.rsplit("/", 1)[1]
    if pid is not None and paper_id != pid:
        raise ValueError(f"图解 {pid} 的原文链接指向 {paper_id}")
    kind = "html" if status.get(paper_id.partition("v")[0]) else "pdf"
    target = f"https://arxiv.org/{kind}/{paper_id}"
    if target == href:
        return source
    # 只更新标题区的原文链接，保留 SVG、正文引用和页脚的原始字节。
    line, col = link.sourceline, link.sourcepos
    assert line is not None and col is not None
    start = len(source) - len(source.split("\n", line - 1)[-1]) + col
    count = 2 if link.get_text(strip=True) == href else 1
    return source[:start] + source[start:].replace(href, target, count)


def public_papers(papers: list[dict]) -> list[dict]:
    # 保留筛选记录供日报去重，公开索引与目录使用同一范围。
    return [paper for paper in papers if paper.get("relevance") != "failed"]


def build(papers: list[dict] | None = None, arxiv_html_status: dict[str, bool] | None = None) -> int:
    if papers is None:
        papers = json.loads((ROOT / "papers.json").read_text(encoding="utf-8"))["database"]
        papers, _ = homepage_catalog(public_papers(papers), EXPLAINERS / 'applications',
                                     ROOT / 'data' / 'paper_context' / 'application-abstracts.json')
    if arxiv_html_status is None:
        arxiv_html_status = cached_availability()
    catalog = {explainer_key(paper): paper for paper in public_papers(papers)}
    dates = {key: paper['published_date'] for key, paper in catalog.items()}
    cards = []
    topic_counts: Counter[str] = Counter()
    pages = [page for page in EXPLAINERS.glob("*.html") if page.stem in dates]
    for page in sorted(pages, key=lambda p: (dates[p.stem], p.stem), reverse=True):
        original = page.read_bytes().decode("utf-8")
        day = dates[page.stem]
        if page.stem.startswith('doi-'):
            links = publication_links(catalog[page.stem]['paper_id'])
            header = BeautifulSoup(original, 'html.parser', parse_only=SoupStrainer('header'))
            if not all(header.find('a', href=url) for url in links):
                raise ValueError(f'{page.stem} 的 DOI 或首页链接不符')
        source = with_fulltext_link(with_published_date(original, day), arxiv_html_status, page.stem)
        if source != original:
            temp = page.with_suffix(".html.tmp")
            temp.write_bytes(source.encode("utf-8"))
            temp.replace(page)
        head = H1.search(source)
        eyebrow = EYEBROW.search(source)
        lead = LEAD.search(source)
        headline = clean(head.group(1)) if head else page.stem
        parts = [clean(part) for part in eyebrow.group(1).split("·")] if eyebrow else []
        labels = parts[1].split("/") if len(parts) > 1 else []
        topics = list(dict.fromkeys(label.strip() for label in labels if label.strip()))
        for topic in topics:
            topic_counts[topic] += 1
        body = clean(lead.group(1)) if lead else ""
        lead_text = body[:80] + ("…" if len(body) > 80 else "")
        text = " ".join([headline, " ".join(topics), day, body[:160]]).lower()
        cards.append(CARD.format(
            pid=page.stem,
            topics=html.escape("|".join(topics), quote=True),
            text=html.escape(text, quote=True),
            headline=html.escape(headline),
            lead=html.escape(lead_text),
            topic_label=html.escape(" / ".join(topics)),
            day=html.escape(day),
            chars=len(re.findall(r"[\u4e00-\u9fff]", source)),
        ))
    chips = []
    for topic, count in topic_counts.most_common(14):
        chips.append(f'<button class="chip" data-topic="{html.escape(topic, quote=True)}">{html.escape(topic)} ({count})</button>')
    OUT.write_text(PAGE.format(count=len(cards), chips="\n  ".join(chips), cards="\n".join(cards)), encoding="utf-8")
    print(f"目录 {len(cards)} 篇，主题 {len(topic_counts)} 个 → {OUT}")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--fulltext"]:
        sys.stdout.write(with_fulltext_link(sys.stdin.read(), cached_availability()))
    elif len(sys.argv) == 4 and sys.argv[1] == '--fulltext' and sys.argv[3] in ('--site', '--standalone'):
        from tools.paper_plates import annotate

        page = annotate(sys.stdin.read(), ROOT, sys.argv[2], standalone=sys.argv[3] == '--standalone')
        sys.stdout.write(with_fulltext_link(page, cached_availability()))
    else:
        sys.exit(build())
