"""给图解页补一段「原文关键图」，图取自论文原页，配注沿用站点的图注分析。

单独跑时遍历 explainers/ 下所有页面；生成流水线在每篇渲染成功后调 insert_for(pid)。
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
EXPLAINERS = ROOT / "explainers"
FIGURES = ROOT / "data" / "figures"
RENDER = ROOT / "tools" / "render_explainer.mjs"

STYLE = (
    ".fig-pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:var(--s-4);margin-top:var(--s-3)}"
    ".fig-pair figure{margin:0}"
    ".fig-pair img{width:100%;height:auto;border:1px solid var(--border);border-radius:var(--r-2);background:#fff}"
    ".fig-pair figcaption{font-size:var(--t-small);color:var(--muted);line-height:1.5;margin-top:var(--s-1)}"
)

SANITIZE = {"对齐": "对应", "闭环": "循环", "落地": "实现", "钉死": "固定", "技术栈": "技术组合"}

NAV = '<a href="#figures">原图</a>'

SECTION = """<section id="figures">
<h2>原文关键图</h2>
<p>下方图片取自论文原文，配注由站点自动摘写，可对照上面的机制与数字一起看。</p>
<div class="fig-pair">
{figures}
</div>
</section>
"""

FIGURE = """<figure>
<img src="../data/figures/previews/{name}" alt="{alt}" loading="lazy">
<figcaption>{caption}{source}</figcaption>
</figure>"""


def clean(text: str) -> str:
    for word, replacement in SANITIZE.items():
        text = text.replace(word, replacement)
    return text


def source_path(pid: str) -> Path | None:
    for path in (
        ROOT / "data" / "explainers" / "agent" / pid / "out" / f"{pid}.src.html",
        ROOT / "data" / "explainers" / "src" / f"{pid}.src.html",
    ):
        if path.exists():
            return path
    return None


def _figure_for_preview(figures: list[dict], preview_name: str) -> dict:
    for figure in figures:
        if not isinstance(figure, dict):
            continue
        preview_src = figure.get("preview_src")
        if isinstance(preview_src, str) and Path(preview_src).name == preview_name:
            return figure
    return {}


def _render_figure_block(
    caption: str,
    preview_name: str,
    source_url: str,
    source_member: str,
) -> str:
    source_label = f"作者源包：{source_member}" if source_member else (
        "论文来源" if source_url.startswith("https://arxiv.org/abs/") else "论文原图"
    )
    source = (
        f' · <a href="{html.escape(source_url, quote=True)}" target="_blank" '
        f'rel="noopener">{html.escape(source_label, quote=True)}</a>'
        if source_url else ""
    )
    return FIGURE.format(
        name=preview_name,
        caption=html.escape(clean(caption), quote=True),
        alt=html.escape(clean(caption)[:40], quote=True),
        source=source,
    )


def pick(pid: str, figures_dir: Path | None = None) -> list[tuple[str, str, str, str, str]]:
    figures_dir = FIGURES if figures_dir is None else figures_dir
    base = pid.split("v")[0]
    analysis_path = figures_dir / f"{pid}_analysis.json"
    if not analysis_path.exists():
        analysis_path = figures_dir / f"{base}_analysis.json"
    if not analysis_path.exists():
        return []
    try:
        analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(analysis, dict):
        return []
    figures_path = figures_dir / f"{base}.json"
    try:
        figures = json.loads(figures_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        figures = []
    if not isinstance(figures, list):
        figures = []
    rows = []
    for key, info in analysis.items():
        if not key.isascii() or not key.isdecimal() or not isinstance(info, dict) or not info.get("relevant"):
            continue
        caption = info.get("caption")
        if not isinstance(caption, str):
            continue
        caption = caption.strip()
        if len(caption) < 12:
            continue
        preview = figures_dir / "previews" / f"{pid}_{int(key) + 1}.jpg"
        if not preview.exists():
            preview = figures_dir / "previews" / f"{base}_{int(key) + 1}.jpg"
        if not preview.exists():
            continue
        figure = _figure_for_preview(figures, preview.name)
        source_url = figure.get("source_url")
        if not isinstance(source_url, str) or not source_url:
            source_url = f"https://arxiv.org/abs/{pid}"
        source_member = figure.get("source_member")
        score = info.get("score", 0)
        rows.append((
            score if isinstance(score, (int, float)) else 0,
            caption,
            preview.name,
            source_url,
            source_member if isinstance(source_member, str) else "",
        ))
    rows.sort(key=lambda row: (-row[0], row[1]))
    return rows[:2]


def has_figure_section(page: str) -> bool:
    if 'data-reading=' in page:
        doc = BeautifulSoup(page, 'html.parser')
        figures = doc.select('figure[data-original]')
        return bool(figures) and all(f.select_one('img[src^="../data/figures/originals/"]') for f in figures)
    section = re.search(r'<section\s+id="figures"\s*>(.*?)</section>', page, re.DOTALL)
    return bool(section and '<img src="../data/figures/previews/' in section[1])


def minimum_originals(pid: str, available: int) -> int:
    return min(available, 4 if pid.startswith('doi-') else 1)


def missing_publication_figures(pid: str, text: str, folder: Path) -> bool:
    catalog = folder.parent / 'explainers' / 'evidence' / 'figures' / f'{pid}.json'
    doc = BeautifulSoup(text, 'html.parser')
    figures = doc.select('figure[data-original]')
    images = doc.select('img[src^="../data/figures/originals/"]')
    if len(images) != len(figures):
        return True
    if not catalog.is_file():
        return bool(figures)
    available = json.loads(catalog.read_bytes())['figures']
    keys = {fig['data-original'] for fig in figures}
    if not available or len(keys) != len(figures) or not keys <= available.keys():
        return True
    if len(keys) < minimum_originals(pid, len(available)):
        return True
    for fig in figures:
        key = fig['data-original']
        item = available[key]
        path = folder / 'originals' / f"{pid}-{key}{Path(item['image']).suffix}"
        src = '../data/figures/originals/' + path.name
        images = fig.select('img')
        if len(images) != 1 or images[0].get('src') != src or images[0].parent.get('href') != src:
            return True
        if [link.get('href') for link in fig.select('small.figure-credit a')] != [item['url'], item['license']]:
            return True
        if path.is_symlink() or not path.is_file() or sha256(path.read_bytes()).hexdigest() != item['sha256']:
            return True
    return False


def needs_figure_repair(pid: str, page: Path, figures_dir: Path | None = None) -> bool:
    """An existing HTML isn't finished when eligible original figures are still missing."""
    if not page.is_file():
        return False
    text = page.read_text(encoding='utf-8')
    if pid.startswith('doi-'):
        return missing_publication_figures(pid, text, figures_dir or FIGURES)
    if 'data-reading=' in text:
        if 'data-original=' not in text:
            return False
        images = BeautifulSoup(text, 'html.parser').select('figure[data-original] img[src]')
        return not has_figure_section(text) or any(not (page.parent / img['src']).is_file() for img in images)
    return bool(pick(pid, figures_dir) and not has_figure_section(text))


def insert_for(pid: str, timeout: float | None = None) -> bool:
    # 出版物的图号、图注和引用位置由研读源稿决定，需与清单一起发布。
    if pid.startswith('doi-'):
        return False
    src = source_path(pid)
    if src is None:
        return False
    source = src.read_text(encoding="utf-8")
    if 'data-reading' in source and BeautifulSoup(source, 'html.parser').select_one('html[data-reading]'):
        if needs_figure_repair(pid, EXPLAINERS / f"{pid}.html"):
            return render(pid, src, source, source, timeout=timeout)
        return False
    if 'id="figures"' in source:
        if NAV in source or '<a href="#limits"' not in source:
            # 中断时源稿可能已补齐原图，成品仍需重新渲染。
            page = EXPLAINERS / f"{pid}.html"
            if has_figure_section(source) and needs_figure_repair(pid, page):
                return render(pid, src, source, source, timeout=timeout)
            return False
        updated = source.replace('<a href="#limits"', NAV + '<a href="#limits"', 1)
        return render(pid, src, source, updated, timeout=timeout)
    rows = pick(pid)
    if not rows:
        return False
    marker = source.find('id="limits"')
    if marker == -1:
        return False
    anchor = source.rfind("<section", 0, marker)
    if anchor == -1:
        return False
    blocks = "\n".join(
        _render_figure_block(
            caption,
            name,
            source_url,
            source_member,
        )
        for _, caption, name, source_url, source_member in rows
    )
    updated = source[:anchor] + SECTION.format(figures=blocks) + "\n" + source[anchor:]
    if "</style>" in updated:
        updated = updated.replace("</style>", STYLE + "\n</style>", 1)
    if '<a href="#limits"' in updated:
        updated = updated.replace('<a href="#limits"', NAV + '<a href="#limits"', 1)
    return render(pid, src, source, updated, timeout=timeout)


def render(
    pid: str,
    src: Path,
    original: str,
    updated: str,
    timeout: float | None = None,
) -> bool:
    out = EXPLAINERS / f"{pid}.html"
    temporary = out.with_name(out.stem + ".figures.tmp" + out.suffix)
    temporary.unlink(missing_ok=True)
    src.write_text(updated, encoding="utf-8")
    try:
        result = subprocess.run(
            ["node", str(RENDER), str(src), "-o", str(temporary)],
            env={**os.environ, 'CELL_AI_PYTHON': sys.executable},
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
            timeout=timeout,
        )
        if result.returncode != 0:
            src.write_text(original, encoding="utf-8")
            temporary.unlink(missing_ok=True)
            return False
        if has_figure_section(updated) and not has_figure_section(temporary.read_text(encoding="utf-8")):
            raise RuntimeError(f"{pid}: rendered page is missing its source figures")
        temporary.replace(out)
    except Exception:
        src.write_text(original, encoding="utf-8")
        temporary.unlink(missing_ok=True)
        raise
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--audit', action='store_true', help='只读检查已发布页面，列出未嵌入论文图片的编号')
    args = parser.parse_args()
    changed = 0
    thin: list[str] = []
    incomplete: list[str] = []
    for page in sorted(EXPLAINERS.glob("*.html")):
        if page.stem == 'index':
            continue
        if not args.audit and insert_for(page.stem):
            changed += 1
        if needs_figure_repair(page.stem, page):
            incomplete.append(page.stem)
        if not has_figure_section(page.read_text(encoding='utf-8')):
            thin.append(page.stem)
    print(f"补图 {changed} 篇，未引用论文图片 {len(thin)} 篇，需要修复 {len(incomplete)} 篇")
    if thin:
        print('未引用论文图片：' + '、'.join(thin if args.audit else thin[:12]))
    if incomplete:
        print('需要核对原图与源稿：' + '、'.join(incomplete))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
