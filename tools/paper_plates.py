import base64
import hashlib
import io
import json
import re
from collections import defaultdict
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, SoupStrainer
from PIL import Image

from tools.publications import page_key

ARXIV = r'\d{4}\.\d{4,6}'
LICENSE = re.compile(r'https://creativecommons\.org/licenses/(by(?:-nc)?(?:-sa|-nd)?)/4\.0/')
SECTIONS = {'problem', 'design', 'mechanism', 'results', 'limits'}
MIME = {'jpg': 'JPEG', 'png': 'PNG', 'webp': 'WEBP'}
PUBLISHERS = frozenset('''arxiv.org www.biorxiv.org www.researchsquare.com www.nature.com jzus.zju.edu.cn
    icpr2026orgteam.github.io aclanthology.org ibp-ran.editorum.ru iccs-meeting.org zhengyushan.github.io
    www.mdpi.com doi.org journals.researchsynergypress.com europepmc.org hal.science pmc.ncbi.nlm.nih.gov
    pure.rug.nl zenodo.org advanced.onlinelibrary.wiley.com iopscience.iop.org ieeexplore.ieee.org
    dl.acm.org kinetik.umm.ac.id ias-iss.org library.utia.cas.cz boa.unimib.it'''.split())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def paper_id(source):
    header = BeautifulSoup(source, 'html.parser', parse_only=SoupStrainer('header'))
    keys = []
    for tag in header.select('a[href]'):
        if tag.find_parent('details'):
            continue
        link = tag['href']
        if link.startswith('https://doi.org/'):
            keys.append(page_key('doi:' + link.removeprefix('https://doi.org/')))
        elif re.fullmatch(rf'https://arxiv\.org/(?:abs|html|pdf)/{ARXIV}(?:v\d+)?', link):
            keys.append(link.rsplit('/', 1)[1])
    return keys[0] if len(keys) == 1 else None


def source_record(folder, data, pid, source_sha):
    require(data['pid'] == pid and data['source_sha256'] == source_sha, f'{pid} 的读图说明与源稿不匹配')
    proof = folder / f'{pid}.json'
    evidence = {}
    if data['proof_sha256'] is not None or pid.startswith('doi-'):
        raw = proof.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == data['proof_sha256'], f'{pid} 的原文证据已变化')
        evidence = json.loads(raw)
    else:
        path = folder.parents[1] / 'paper_context' / f"{pid.partition('v')[0]}.txt"
        require(hashlib.sha256(path.read_bytes()).hexdigest() == data['context_sha256'], f'{pid} 的正文已变化')
    version = data['arxiv']
    if pid.startswith('doi-'):
        require(page_key('doi:' + evidence['doi']) == pid, 'DOI 与论文不符')
        if not version:
            return evidence['url']
        target = evidence['url'].removeprefix('https://arxiv.org/pdf/')
    else:
        target = pid
    require(re.fullmatch(ARXIV + r'v[1-9]\d*', version), f'{pid} 的 arXiv 版本无效')
    if target != version:
        pin = data.get('version_proof', {})
        require(target == version.partition('v')[0] and pin.get('version') == version
                and pin.get('url') == 'https://arxiv.org/pdf/' + version
                and type(pin.get('matching_pages')) is int and pin['matching_pages'] >= 2
                and all(re.fullmatch('[a-f0-9]{64}', pin.get(field, ''))
                        for field in ('pdf_sha256', 'abstract_sha256')), f'{pid} 缺少与原文匹配的版本证据')
    return 'https://arxiv.org/pdf/' + version


def check_reference(item, data, target):
    key, url, kind = item['key'], item['url'], item['kind']
    require(re.fullmatch(r'F[1-9]\d?', key) and item['section'] in SECTIONS, '图号或章节无效')
    require(kind in ('asset', 'page', 'link', 'mention'), '图示类型无效')
    require(re.fullmatch('[a-f0-9]{64}', item['document_sha256']) and item['text'].strip(), '缺少原文依据')
    require(8 <= len(item['note']) <= 240 and not re.search(r'[<>@\r\n]|https?:', item['note']), '读图说明无效')
    link = urlsplit(url)
    require(link.scheme == 'https' and link.hostname == link.netloc and link.hostname in PUBLISHERS
            and not re.search(r'[\s\\\x00-\x1f\x7f]', url), '来源地址无效')
    require(not link.query or (link.hostname == 'jzus.zju.edu.cn' and re.fullmatch(r'doi=10\.\d+/[\w.-]+', link.query)),
            '来源地址包含未验证的查询参数')
    base, _, anchor = url.partition('#')
    html = 'https://arxiv.org/html/' + data['arxiv'] if data['arxiv'] else None
    if kind == 'mention':
        require(base == target and not item.get('page') and not anchor, '正文出处与论文不符')
    elif item.get('page'):
        require(kind != 'asset' and base == target and type(item['page']) is int and item['page'] > 0
                and anchor == f"page={item['page']}", '图页地址或页码不符')
    else:
        require(kind != 'page' and (base == html or (base == target and link.hostname == 'www.biorxiv.org'))
                and re.fullmatch(r'(?:[\w:-]+\.)*' + key, anchor), '图号与原文锚点不符')
    if kind in ('page', 'asset'):
        # 转载许可不再作为页内展示的前提，页面按原文来源展示，许可未知时不标 CC 徽标。
        require(item['approved'] is True and data['credit'].strip(), '缺少插图署名')


def image_tag(root, data, item, standalone, title):
    ext = item['ext']
    require(ext in MIME, '图片格式不受支持')
    name = f"{data['pid']}-{item['key']}.{ext}"
    folder = root / 'data/figures/previews'
    path = folder / name
    require(not path.is_symlink() and path.resolve().parent == folder.resolve(), '图片路径无效')
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == item['sha256'], f'{name} 的图片摘要不符')
    with Image.open(io.BytesIO(raw)) as img:
        img.load()
        require(img.format == MIME[ext] and img.size == (item['width'], item['height'])
                and not getattr(img, 'is_animated', False),
                f'{name} 的格式或尺寸不符')
        width, height = img.size
    src = '../data/figures/previews/' + name
    if standalone:
        src = f'data:image/{MIME[ext].lower()};base64,' + base64.b64encode(raw).decode('ascii')
    tag = f'<img src="{src}" width="{width}" height="{height}" alt="{escape(title)}">'
    return tag if standalone else f'<a href="{src}" target="_blank" rel="noopener noreferrer">{tag}</a>'


def card(root, data, item, standalone):
    key, kind = item['key'], item['kind']
    number = key[1:]
    target = escape(item['url'])
    title = f'论文图 {number}'
    if item.get('page'):
        title += f" · PDF 第 {item['page']} 页"
    picture = credit = ''
    if kind in ('asset', 'page'):
        title += ' · 整页预览' if kind == 'page' else ' · 原文插图'
        picture = image_tag(root, data, item, standalone, title)
        credit = f'<details><summary>图片署名</summary>{escape(data["credit"])}</details>'
        if data['license']:
            license_name = data['license'].split('/')[-3].upper()
            credit += (f' · <a rel="license noopener noreferrer" target="_blank" href="{escape(data["license"])}">'
                       f'CC {license_name} 4.0</a>')
    if kind == 'mention':
        title = f'原文提到的图 {number}'
    action = '打开原文查找图号' if kind == 'mention' else '打开论文对应位置'
    if data['arxiv'] and data['pid'].startswith('doi-'):
        title += ' · 作者预印本'
    return (f'<aside data-paper-preview="{key}" data-preview-kind="{kind}"><strong>{title}</strong>'
            f'{picture}<div>{escape(item["note"])}</div><small><a target="_blank" rel="noopener noreferrer" '
            f'href="{target}">{action} ↗</a>{credit}</small></aside>')


STYLE = '''<style data-plate-style>
aside[data-paper-preview]{margin:1.3em 0;padding:1em;box-sizing:border-box;min-width:0;max-width:100%;border:1px solid #80989d66;border-radius:12px;line-height:1.7;overflow-wrap:anywhere}
aside[data-paper-preview]>strong{display:block;font-size:.91em;margin-bottom:.4em}
aside[data-paper-preview] img{display:block;width:100%;height:auto;max-width:100%;background:#fff;cursor:zoom-in}
aside[data-paper-preview]>a{display:block;padding:0;margin:.65em 0}
aside[data-paper-preview]>small{display:block;margin-top:.55em;font-size:.84em}
aside[data-paper-preview] a{text-decoration:underline;text-underline-offset:.18em}
aside[data-paper-preview] summary{cursor:pointer}
</style>'''


def annotate(source: str, root: Path, source_sha: str, *, standalone: bool) -> str:
    folder = root / 'data/explainers/evidence'
    plates = folder / 'plates'
    if not plates.is_dir():
        return source
    pid = paper_id(source)
    if not pid or not (plates / f'{pid}.json').is_file():
        return source
    data = json.loads((plates / f'{pid}.json').read_bytes())
    target = source_record(folder, data, pid, source_sha)
    record = json.loads((plates / 'verified' / f'{pid}.json').read_bytes())
    require(record['pid'] == pid and record['target'] == target and record['arxiv'] == data['arxiv']
            and record.get('version_proof') == data.get('version_proof')
            and record['license'] == data['license'] and record['credit'] == data['credit'], '图源版本或署名不符')
    doc = BeautifulSoup(source, 'html.parser')
    require(not doc.select_one('aside[data-paper-preview]') and doc.head, '页面含重复的读图说明或缺少页头')
    items = data['items']
    require(0 < len(items) <= 6 and len({item['key'] for item in items}) == len(items), '图号重复或数量无效')
    # 只在章节的直属元素前插入内容，保留原有 SVG、数学公式、交互脚本和证据的原始字节。
    starts = [0]
    for line in source.split('\n'):
        starts.append(starts[-1] + len(line) + 1)
    changes = defaultdict(list)
    for item in items:
        check_reference(item, data, target)
        if item.get('page') and data.get('version_proof'):
            require(item['document_sha256'] == data['version_proof']['pdf_sha256'], '图页与已确认版本不符')
        proof = record['figures'][item['key']]
        require(proof == {k: v for k, v in item.items() if k not in ('note', 'section')}, '单图与图源记录不符')
        sections = doc.select(f'body section#{item["section"]}')
        require(len(sections) == 1, f'{pid} 缺少唯一的读图章节')
        headings = sections[0].select(':scope > h2, :scope > div.sec-head > h2')
        # 同一章节可能含多个小节，章节说明放在首个标题下。
        require(headings, f'{pid} 缺少章节标题')
        heading = headings[0] if headings[0].parent is sections[0] else headings[0].parent
        following = heading.find_next_siblings()
        require(following, '读图章节没有正文')
        index = 0
        for _ in range(2):
            if following[index].name != 'p':
                break
            after = index + 1
            if after < len(following) and 'paper-reference' in following[after].get('class', []):
                after += 1
            if after >= len(following):
                break
            index = after
        node = following[index]
        location = starts[node.sourceline - 1] + node.sourcepos
        require(source[location] == '<', '章节位置不符')
        changes[location].append(card(root, data, item, standalone))
    for offset in sorted(changes, reverse=True):
        source = source[:offset] + '\n'.join(changes[offset]) + '\n' + source[offset:]
    require(source.count('</head>') == 1, '页头结构不符')
    return source.replace('</head>', STYLE + '</head>', 1)
