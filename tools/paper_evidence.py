from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import nature_figures, pmc_figures  # noqa: E402
from tools.publications import page_key, publication_links  # noqa: E402

STORE = ROOT / 'data' / 'explainers' / 'evidence'
PROFILE = 'openpaper-v1'


def clean(node) -> str:
    return ' '.join(node.get_text(' ', strip=True).split())


def rows_of(table) -> list[list[str]]:
    rows = []
    for row in table.select('tr'):
        values = []
        for cell in row.find_all(['th', 'td'], recursive=False):
            span = int(cell.get('colspan', '1'))
            if not 1 <= span <= 256 or cell.get('rowspan', '1') != '1':
                return []
            values.extend([clean(cell)] * span)
        if values:
            rows.append(values)
    return rows


def extract_html(pid: str, body: str) -> dict:
    soup = BeautifulSoup(body, 'html.parser')
    article = soup.select_one('article')
    if not article:
        raise ValueError(f'{pid} 缺少论文正文')
    for node in article.select('script,style,nav,footer'):
        node.decompose()
    for math in article.select('math'):
        math.replace_with(math.get('alttext') or clean(math))
    url = f'https://arxiv.org/html/{pid}'
    entries = {}
    for node in article.select('figure[id], .ltx_equation[id], .ltx_para[id], .ltx_abstract[id], section[id] > p[id]'):
        key = node['id']
        if not re.fullmatch(r'[a-zA-Z0-9_.:-]+', key) or not clean(node):
            continue
        item = {'text': clean(node), 'url': f'{url}#{key}'}
        if node.name == 'figure' and node.select_one('table.ltx_tabular') and 'ltx_table' in node.get('class', []):
            item['rows'] = rows_of(node.select_one('table.ltx_tabular'))
            item['caption'] = clean(node.figcaption) if node.figcaption else key
        if node.name == 'figure' and 'ltx_figure' in node.get('class', []) and node.figcaption:
            images = node.select('img[src]')
            if len(images) == 1 and Path(images[0]['src']).suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}:
                item['image'] = images[0]['src']
        entries[key] = item
    if not entries:
        raise ValueError(f'{pid} 论文正文缺少可引用的章节')
    return entries


def download(pid: str) -> dict:
    response = requests.get(f'https://arxiv.org/html/{pid}', timeout=35)
    if response.status_code == 404 or 'No HTML for' in response.text or 'HTML is not available' in response.text:
        pdf = requests.get(f'https://arxiv.org/pdf/{pid}', timeout=60)
        pdf.raise_for_status()
        pages = PdfReader(io.BytesIO(pdf.content)).pages
        entries = {}
        for i, page in enumerate(pages, 1):
            text = ' '.join(page.extract_text().split())
            if text:
                entries[f'P{i}'] = {'text': text, 'url': f'https://arxiv.org/pdf/{pid}#page={i}'}
        if not entries:
            raise ValueError(f'{pid} 缺少可核验的 PDF 原文')
        return entries
    response.raise_for_status()
    return extract_html(pid, response.content.decode('utf-8'))


def publication_proof(pid: str) -> dict:
    if not re.fullmatch(r'doi-[0-9a-f]{24}', pid):
        raise ValueError('出版物文件编号无效')
    proof = json.loads((STORE / f'{pid}.json').read_text(encoding='utf-8'))
    if page_key('doi:' + proof['doi']) != pid:
        raise ValueError(f'{pid} 与全文 DOI 不符')
    url = proof['url']
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username is not None or parts.fragment:
        raise ValueError(f'{pid} 全文地址无效')
    if not proof['version'].strip() or not proof['entries']:
        raise ValueError(f'{pid} 缺少版本或原文')
    body_size = 0
    for key, item in proof['entries'].items():
        if not re.fullmatch(r'[ABP][1-9]\d*', key) or not item['text'].strip() or 'image' in item:
            raise ValueError(f'{pid} 原文编号或内容无效：{key}')
        if item['url'].partition('#')[0] != url:
            raise ValueError(f'{pid} 引用来源与全文不同：{key}')
        if not key.startswith('A'):
            body_size += len(item['text'])
    if body_size < 3800:
        raise ValueError(f'{pid} 缺少可核验的正文')
    return proof


def header_key(doc, *, rendered=False) -> str:
    links = doc.select('header a[href^="https://arxiv.org/abs/"], header a[href^="https://doi.org/"]')
    if rendered:
        # 成品中的原文页码链接由 add_references 生成，源稿仍逐一核对全部链接。
        links = [a for a in links if a.find_parent('details', class_='paper-reference') is None]
    if len(links) != 1:
        raise ValueError('页头须提供唯一的论文链接')
    link = links[0]['href']
    if link.startswith('https://doi.org/'):
        canonical, back = publication_links(link)
        targets = [node['href'] for node in doc.select('header a[href^="../index.html#paper-"]')]
        if link != canonical or targets != [back]:
            raise ValueError('页头的 DOI 与首页论文链接不符')
        return page_key('doi:' + link.removeprefix('https://doi.org/'))
    return link.removeprefix('https://arxiv.org/abs/')


def publication_entries(pid: str, proof: dict, *, fetch=False) -> dict:
    provider = pmc_figures if pmc_figures.article_id(proof) else nature_figures
    figures = provider.load(pid, proof, STORE, ROOT / 'data' / 'figures' / 'originals', fetch=fetch)
    return {**proof['entries'], **figures}


def load(pid: str, *, fetch=False) -> dict:
    if pid.startswith('doi-'):
        return publication_entries(pid, publication_proof(pid), fetch=fetch)
    if not re.fullmatch(r'\d{4}\.\d{4,6}(?:v\d+)?', pid):
        raise ValueError('论文编号无效')
    path = STORE / f'{pid}.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    if not fetch:
        raise FileNotFoundError(f'{pid} 缺少论文证据文件')
    entries = download(pid)
    STORE.mkdir(exist_ok=True, parents=True)
    tmp = STORE / f'{pid}.{uuid4().hex}.tmp'
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)
    return entries


def material(pid: str) -> str:
    lines = ['【论文证据】同一版本的论文原文。方括号为来源 ID。表格按原文顺序展开同组列。']
    for key, item in load(pid, fetch=True).items():
        if item.get('rows'):
            lines.append(f'[{key}] {item["caption"]}')
            for row, values in enumerate(item['rows'], 1):
                lines.append(f'行{row} ' + ' | '.join(f'{col}:{value}' for col, value in enumerate(values, 1)))
        else:
            kind = '可用原图 ' if 'image' in item else ''
            lines.append(f'[{key}] {kind}{item["text"]}')
    return '\n'.join(lines)


def original(pid: str, key: str, item: dict) -> str:
    import generate_index as index

    if pid.startswith('doi-'):
        path = nature_figures.original(index.ORIGINAL_FIGURES_DIR, pid, key, item)
        return '../' + path.relative_to(ROOT).as_posix()
    rel = item['image']
    url = f'https://arxiv.org/html/{pid}'
    ref = index._archive_figure_reference(pid, rel)
    if ref is None:
        ref = {'source_url': index._normal_figure_url(pid, url, rel)}
    if 'v' in pid and f'/{pid}/' not in ref['source_url'] + '/':
        raise ValueError(f'{key} 图片与论文版本不一致')
    folder = index.ORIGINAL_FIGURES_DIR
    cache = index.FIGURES_DIR / f"{pid.split('v')[0]}.json"
    if cache.exists():
        for row in json.loads(cache.read_text(encoding='utf-8')):
            if row.get('source_url') == ref['source_url'] and row.get('source_member') == ref.get('source_member'):
                path = ROOT / row['src']
                if path.parent == folder and path.is_file():
                    index._decode_figure_payload(path.read_bytes())
                    return '../' + path.relative_to(ROOT).as_posix()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{pid}-{key}{Path(rel).suffix.lower()}'
    if not path.exists():
        payload = index._download_figure_payload(**ref)
        index._decode_figure_payload(payload)
        tmp = path.with_suffix(f'.{uuid4().hex}.tmp')
        tmp.write_bytes(payload)
        tmp.replace(path)
    index._decode_figure_payload(path.read_bytes())
    return '../' + path.relative_to(ROOT).as_posix()
