# 图解目录使用论文原题译名、首次发表日期和图解页的完整导语。

from __future__ import annotations

import html
import json
import os
import re
import sys
import uuid
from collections import Counter
from datetime import date, datetime
from functools import cache
from pathlib import Path

from bs4 import BeautifulSoup, SoupStrainer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from text_render import title_text  # noqa: E402
from tools.explainer_applications import APPLICATIONS, APPLICATION_TOPICS, application_methods, applications_for  # noqa: E402
from tools.publications import explainer_key, homepage_catalog, publication_links  # noqa: E402
from translation_quality import is_usable_translation  # noqa: E402

EXPLAINERS = ROOT / "explainers"
OUT = EXPLAINERS / "index.html"


def _unique_tmp_path(path):
    """同目录唯一临时名（pid+uuid）：并发写同一目标不共用固定 .tmp 互相踩。"""
    return path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")


EYEBROW = re.compile(r'class="(?:ve-)?eyebrow">(.*?)</(?:p|div)>', re.S)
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
.filters{{max-width:1080px;margin:16px auto 0;padding:0 24px;font-size:14px}}
.filters summary{{font-weight:600;cursor:pointer;width:fit-content}}
.chips{{margin-top:8px;display:flex;flex-wrap:wrap;gap:8px}}
.chip{{border:1px solid var(--line);background:var(--surface);color:var(--ink);border-radius:999px;padding:5px 12px;font-size:13px;cursor:pointer}}
.chip:hover{{border-color:var(--accent)}}
.chip[aria-pressed=true]{{background:var(--chip);border-color:var(--accent);color:var(--accent);font-weight:600}}
.app-label,#selected-topic{{color:var(--accent)}}
main{{max-width:1080px;margin:20px auto 64px;padding:0 24px}}
.card{{position:relative;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 16px;padding:13px 12px;overflow-wrap:anywhere}}
.card h2,.card p{{grid-column:1/-1;margin:0}}
.card h2{{font:600 17px/1.5 "Noto Serif SC","Songti SC",serif}}
.card h2 a{{color:inherit;text-decoration:none}}
.card h2 a::after{{content:"";position:absolute;inset:0}}
.card p{{font-size:14px;color:var(--muted)}}
.card p:has(span:not([hidden])){{position:relative}}
.meta,time{{font-size:13px;color:var(--muted);align-self:center}}
.meta{{display:flex;align-items:center;flex-wrap:wrap;gap:0 12px}}
.toggle{{position:relative;border:0;padding:3px 4px;min-height:28px;background:transparent;color:var(--accent);font:inherit;cursor:pointer}}
.toggle:hover{{text-decoration:underline}}
.toggle::after{{content:"";display:inline-block;width:6px;height:6px;margin:0 3px 3px 7px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(45deg)}}
.toggle[aria-expanded=true]::after{{transform:rotate(225deg);margin-bottom:0}}
time{{font-variant-numeric:tabular-nums;white-space:nowrap}}
[data-view=list] .card{{border-bottom:1px solid var(--line)}}
[data-view=list] .card:first-child{{border-top:1px solid var(--line)}}
[data-view=list] .card:hover{{background:var(--chip)}}
[data-view=grid]{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(300px,100%),1fr));gap:14px}}
[data-view=grid] .card{{grid-template-rows:auto 1fr auto;padding:16px 18px;gap:10px;border:1px solid var(--line);border-radius:14px;background:var(--surface)}}
[data-view=grid] .card:hover{{border-color:var(--accent)}}
.card:hover h2{{color:var(--accent)}}
.empty{{grid-column:1/-1;color:var(--muted);text-align:center;margin:24px auto}}
@media (max-width:540px){{
 header,.tools,.filters,main{{padding-inline:16px}}
 header{{padding-top:22px}}
 .chips{{gap:6px}}
 .chip{{padding:6px 10px;min-height:34px}}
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
  <input id="q" type="search" placeholder="搜索标题、应用、主题或日期" aria-label="搜索图解">
  <div class="views" role="group" aria-label="目录视图">
    <button type="button" data-mode="list" aria-controls="list" aria-pressed="true"><svg aria-hidden="true" viewBox="0 0 16 16"><path d="M0 2h2v2H0zM4 2h12v2H4zM0 7h2v2H0zM4 7h12v2H4zM0 12h2v2H0zM4 12h12v2H4z"/></svg>列表</button>
    <button type="button" data-mode="grid" aria-controls="list" aria-pressed="false"><svg aria-hidden="true" viewBox="0 0 16 16"><path d="M1 1h6v6H1zM9 1h6v6H9zM1 9h6v6H1zM9 9h6v6H9z"/></svg>网格</button>
  </div>
</div>
<div class="filters"{app_hidden}>
  <strong>算法应用</strong>
  <div class="chips" id="applications" role="group" aria-label="算法应用">
    <button class="chip" data-app="" aria-pressed="true">不限应用</button>
    {app_chips}
  </div>
</div>
<details class="filters" id="research" open>
  <summary>研究主题<span id="selected-topic"></span></summary>
  <div class="chips" id="chips" role="group" aria-label="研究主题">
    <button class="chip" data-topic="" aria-pressed="true">全部</button>
    {chips}
  </div>
</details>
<main id="list" data-view="list">
{cards}
  <p class="empty" id="empty" hidden>没有匹配的图解，换个词试试。</p>
</main>
<script>
const q = document.getElementById('q');
const chips = document.getElementById('chips');
const appButtons = document.querySelectorAll('#applications [data-app]');
const appNames = new Map();
for (const button of appButtons) {{
  if (button.dataset.name) appNames.set(button.dataset.name.toLowerCase(), button.dataset.app);
}}
const cards = document.querySelectorAll('.card');
const shown = document.getElementById('shown');
const empty = document.getElementById('empty');
const list = document.getElementById('list');
for (const button of list.querySelectorAll('.toggle')) {{
  const rest = document.getElementById(button.getAttribute('aria-controls'));
  rest.hidden = true;
  button.hidden = false;
  button.addEventListener('click', () => {{
    rest.hidden = !rest.hidden;
    button.setAttribute('aria-expanded', String(!rest.hidden));
    button.textContent = rest.hidden ? '展开摘要' : '收起摘要';
  }});
}}
const views = document.querySelectorAll('.views button');
const viewKey = 'cell-ai-explainer-view';
const canRemember = location.origin !== 'null';
function setView(mode) {{
  list.dataset.view = mode;
  views.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.mode === mode)));
}}
let app = '';
let topic = '';
let keyword = '';
function apply() {{
  let n = 0;
  const searchApp = appNames.get(keyword);
  for (const card of cards) {{
    const apps = card.dataset.apps.split('|');
    const okApp = !app || apps.includes(app);
    const okTopic = !topic || card.dataset.topic.split('|').includes(topic);
    const okWord = searchApp ? apps.includes(searchApp) : !keyword || card.dataset.text.includes(keyword);
    const show = okApp && okTopic && okWord;
    card.hidden = !show;
    if (show) n += 1;
  }}
  shown.textContent = n;
  empty.hidden = n !== 0;
}}
function selectApp(value) {{
  app = value;
  appButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.app === app)));
  apply();
}}
const initialApp = new URLSearchParams(location.search).get('app');
if (initialApp && [...appButtons].some(b => b.dataset.app === initialApp)) selectApp(initialApp);
appButtons.forEach(button => button.addEventListener('click', () => {{
  selectApp(button.dataset.app);
  if (canRemember) {{
    const url = new URL(location.href);
    if (app) url.searchParams.set('app', app);
    else url.searchParams.delete('app');
    history.replaceState(null, '', url);
  }}
}}));
if (matchMedia('(max-width:540px)').matches) document.getElementById('research').open = false;
q.addEventListener('input', () => {{ keyword = q.value.trim().toLowerCase(); apply(); }});
chips.addEventListener('click', (event) => {{
  const btn = event.target.closest('.chip');
  if (!btn) return;
  topic = btn.dataset.topic;
  chips.querySelectorAll('.chip').forEach(c => c.setAttribute('aria-pressed', String(c === btn)));
  document.getElementById('selected-topic').textContent = topic ? ' · ' + topic : '';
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

CARD = """<article class="card" data-topic="{topics}" data-apps="{apps}" data-text="{text}">
<h2><a href="{pid}.html">{headline}</a></h2>
<p>{lead}</p>
<div class="meta">{app_label}<span>{topic_label}{chars} 字</span>{toggle}</div>
<time datetime="{day}">{day}</time>
</article>"""


@cache
def publication_titles() -> dict[str, str]:
    path = Path(__file__).with_name('publication_titles_zh.json')
    return json.loads(path.read_text(encoding='utf-8'))


def translated_title(paper: dict, translations: dict) -> str:
    # 出版物和人工校订的译文按完整原题匹配，其他论文使用对应版本的翻译记录。
    titles = publication_titles()
    if paper['title'] in titles:
        title = titles[paper['title']]
    else:
        title = translations.get(explainer_key(paper), {}).get('title_zh')
    if not is_usable_translation(title, min_chinese=2) or len(title.strip().splitlines()) != 1:
        raise ValueError(f'{explainer_key(paper)} 缺少论文原题的中文译名')
    return title_text(title.strip())


def summary_markup(body: str, pid: str) -> tuple[str, str]:
    if len(body) <= 80:
        return html.escape(body), ''
    # 优先在句末收起，只有启用交互后才隐藏后文。
    for marks in ('。！？', '；，：'):
        ends = [i + 1 for i, char in enumerate(body) if char in marks and 16 <= i < len(body) - 12]
        if ends:
            end = min(ends, key=lambda i: abs(i - 64))
            lead = f'{html.escape(body[:end])}<span id="more-{pid}">{html.escape(body[end:])}</span>'
            toggle = (f'<button type="button" class="toggle" aria-controls="more-{pid}" '
                      'aria-expanded="false" hidden>展开摘要</button>')
            return lead, toggle
    return html.escape(body), ''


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
    # 链接缓存是外部 JSON：字符串 "false"/数字 0 按真假选链接会选反，
    # 入口处只认真正的布尔值，畸形条目直接报错（快速失败）。
    availability = {}
    for pid, item in cache.items():
        value = item.get("html_available") if isinstance(item, dict) else None
        if type(value) is not bool:
            raise ValueError(f"链接缓存 {pid} 的 html_available 不是布尔值：{value!r}")
        availability[pid] = value
    return availability


def cached_availability() -> dict[str, bool]:
    path = ROOT / "data" / "arxiv_link_status.json"
    return html_availability(json.loads(path.read_text(encoding="utf-8")))


def with_fulltext_link(source: str, status: dict[str, bool], pid: str | None = None,
                       *, header: BeautifulSoup | None = None) -> str:
    if header is None:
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


def build(papers: list[dict] | None = None, arxiv_html_status: dict[str, bool] | None = None,
          translations: dict | None = None) -> int:
    if papers is None:
        papers = json.loads((ROOT / "papers.json").read_text(encoding="utf-8"))["database"]
        papers, _ = homepage_catalog(public_papers(papers), EXPLAINERS / 'applications',
                                     ROOT / 'data' / 'paper_context' / 'application-abstracts.json')
    if arxiv_html_status is None:
        arxiv_html_status = cached_availability()
    if translations is None:
        translations = json.loads((ROOT / 'data' / 'translations.json').read_text(encoding='utf-8'))
    catalog = {explainer_key(paper): paper for paper in public_papers(papers)}
    dates = {key: paper['published_date'] for key, paper in catalog.items()}
    cards = []
    topic_counts: Counter[str] = Counter()
    app_counts: Counter[str] = Counter()
    pages = [page for page in EXPLAINERS.glob("*.html") if page.stem in dates]
    for page in sorted(pages, key=lambda p: (dates[p.stem], p.stem), reverse=True):
        paper = catalog[page.stem]
        headline = translated_title(paper, translations)
        original = page.read_bytes().decode("utf-8")
        day = dates[page.stem]
        source = with_published_date(original, day)
        header = BeautifulSoup(source, 'html.parser', parse_only=SoupStrainer('header'))
        if page.stem.startswith('doi-'):
            links = publication_links(paper['paper_id'])
            if not all(header.find('a', href=url) for url in links):
                raise ValueError(f'{page.stem} 的 DOI 或首页链接不符')
        lead = header.select_one('p.lead')
        if not lead or not lead.get_text(strip=True):
            raise ValueError(f'{page.stem} 缺少图解摘要')
        body = ' '.join(lead.get_text().split())
        source = with_fulltext_link(source, arxiv_html_status, page.stem, header=header)
        if source != original:
            temp = _unique_tmp_path(page)
            try:
                temp.write_bytes(source.encode("utf-8"))
                temp.replace(page)
            except BaseException:
                temp.unlink(missing_ok=True)
                raise
        eyebrow = EYEBROW.search(source)
        parts = [clean(part) for part in eyebrow.group(1).split("·")] if eyebrow else []
        labels = parts[1].split("/") if len(parts) > 1 else []
        topics = list(dict.fromkeys(label.strip() for label in labels if label.strip()))
        abstract = translations.get(page.stem, {}).get('abstract_zh', '')
        apps = applications_for(paper, headline, body, abstract)
        app_counts.update(apps)
        topics.extend(method for method in application_methods(paper, headline, apps) if method not in topics)
        names = [APPLICATIONS[key] for key in apps]
        app_label = f'<span class="app-label">{html.escape(" / ".join(names))}</span>' if names else ''
        research = [t for t in topics if t not in names and not (apps and t in APPLICATION_TOPICS)]
        topic_counts.update(research)
        lead_text, toggle = summary_markup(body, page.stem)
        aliases = 'EB球 拟胚体 胚状体 胚样体' if 'eb' in apps else ''
        text = ' '.join([headline, title_text(paper['title']), *topics, *names, aliases, day, body]).lower()
        cards.append(CARD.format(
            pid=page.stem,
            topics=html.escape("|".join(topics), quote=True),
            apps='|'.join(apps),
            app_label=app_label,
            text=html.escape(text, quote=True),
            headline=html.escape(headline),
            lead=lead_text,
            toggle=toggle,
            topic_label=html.escape(' / '.join(research) + ' · ') if research else '',
            day=html.escape(day),
            chars=len(re.findall(r"[\u4e00-\u9fff]", source)),
        ))
    app_chips = [
        f'<button class="chip" data-app="{key}" data-name="{html.escape(name)}" '
        f'aria-pressed="false">{html.escape(name)} ({app_counts[key]})</button>'
        for key, name in APPLICATIONS.items() if app_counts[key]
    ]
    chips = []
    for topic, count in topic_counts.most_common(14):
        chips.append(f'<button class="chip" data-topic="{html.escape(topic)}" aria-pressed="false">{html.escape(topic)} ({count})</button>')
    OUT.write_text(PAGE.format(count=len(cards), app_hidden='' if app_chips else ' hidden',
                               app_chips='\n    '.join(app_chips), chips='\n    '.join(chips),
                               cards='\n'.join(cards)), encoding='utf-8')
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
