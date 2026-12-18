from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

import requests

from tools.nature_figures import LICENSE, THIRD_PARTY, normalized, store_new

BUCKET = 'https://pmc-oa-opendata.s3.amazonaws.com/'
PAGE = re.compile(r'https://pmc\.ncbi\.nlm\.nih\.gov/articles/(PMC[1-9][0-9]*)/')
LABEL = re.compile(r'(?:Fig(?:ure)?\.?\s*)?([1-9][0-9]*)\.?', re.I)
GRAPHIC = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*\.(?:jpg|jpeg|webp|png)')
CREDIT = re.compile(r'biorender|created with|reprinted|adapted (?:by|with)|taken from|used by permission', re.I)
FORMATS = {'.jpg': 'JPEG', '.jpeg': 'JPEG', '.png': 'PNG', '.webp': 'WEBP'}
HREF = '{http://www.w3.org/1999/xlink}href'


def text(node):
    return ' '.join(''.join(node.itertext()).split()) if node is not None else ''


def article_id(proof):
    page = PAGE.fullmatch(proof['url'])
    return page[1] if page and proof.get('version') == 'PMC 正文' else None


def get(url, limit):
    with requests.get(url, timeout=45, allow_redirects=False, stream=True) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError('PMC 未返回原始文件')
        data = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            if len(data) + len(chunk) > limit:
                raise ValueError('PMC 文件超过大小限制')
            data.extend(chunk)
        return bytes(data)


def fetch_xml(pmc, version=None):
    listing = ET.fromstring(get(f'{BUCKET}?list-type=2&prefix={pmc}.', 2_000_000))
    if listing.findtext('{*}IsTruncated') != 'false':
        raise ValueError('PMC 文件目录不完整')
    files = [k.text for k in listing.findall('.//{*}Key')
             if k.text and re.fullmatch(rf'({pmc}\.[1-9][0-9]*)/\1\.xml', k.text)]
    if version is not None:
        files = [key for key in files if key == f'{version}/{version}.xml']
        if not files:
            raise ValueError(f'{pmc} 未找到正文对应版本')
    if not files:
        return None
    if len(files) != 1:
        raise ValueError(f'{pmc} 存在多个版本，需要核对导入时的版本号')
    return files[0].split('/')[0], get(BUCKET + files[0], 16_000_000)


def article_license(meta):
    # 文本挖掘标记不能单独证明允许转载，须同时核对面向读者的许可声明。
    nodes = meta.findall('permissions/license')
    if len(nodes) != 1:
        return None
    node = nodes[0]
    refs = node.findall('{*}license_ref')
    urls = {text(n).replace('http://', 'https://', 1) for n in refs}
    if len(urls) != 1:
        return None
    url = urls.pop()
    match = LICENSE.fullmatch(url)
    if not match or not node.findall('license-p'):
        return None
    kind = match[1]
    declared = 'cc' + kind.replace('-', '') + 'license'
    if any(n.get('content-type', declared) != declared for n in refs):
        return None
    statement = ' '.join(text(p) for p in node.findall('license-p'))
    if any(version != '4.0' for version in re.findall(r'\b\d+\.\d+\b', statement)):
        return None
    links = [n.get(HREF) for n in node.findall('license-p//ext-link') if 'creativecommons.org/' in n.get(HREF, '')]
    links.extend(re.findall(r'https?://creativecommons\.org/licenses/[\w-]+/[0-9.]+/', statement))
    if node.get(HREF):
        links.append(node.get(HREF))
    if any(link.replace('http://', 'https://', 1) != url for link in links):
        return None
    codes = {s.lower() for s in re.findall(r'\bCC[ -](BY(?:-[A-Z]{2})*)\b', statement, re.I)}
    for name in re.findall(r'\bCreative Commons Attribution(?:-[A-Za-z]+)*', statement, re.I):
        codes.add(name.lower().replace('creative commons attribution', 'by')
                  .replace('-noncommercial', '-nc').replace('-noderivatives', '-nd'))
    if codes and codes != {kind}:
        return None
    if not links and not re.search(rf'\bCC[ -]{kind} 4\.0\b', statement, re.I):
        return None
    return url


def article_figures(proof, version, xml, *, imported_version=None):
    pmc = article_id(proof)
    article = ET.fromstring(xml)
    meta = article.find('./front/article-meta')
    if not pmc or not re.fullmatch(rf'{pmc}\.[1-9][0-9]*', version) or meta is None or article.tag != 'article':
        raise ValueError('PMC 文章或版本无效')
    versions = {v for v in (imported_version, proof.get('pmc_version')) if v is not None}
    if (versions and versions != {version}) or (not versions and version != f'{pmc}.1'):
        raise ValueError('PMC 与导入的正文版本不符')
    for attr, value in [('pmcid', pmc), ('pmcid-ver', version), ('doi', proof['doi'])]:
        ids = [text(x).casefold() for x in meta.findall(f'article-id[@pub-id-type="{attr}"]')]
        if ids != [value.casefold()]:
            raise ValueError(f'PMC {attr} 与正文不符')
    license_url = article_license(meta)
    if not license_url:
        return {}
    author = text(meta.find('contrib-group/contrib[@contrib-type="author"]/name/surname'))
    if not author:
        return {}
    copyright = text(meta.find('permissions/copyright-statement'))
    credit = ' · '.join(s for s in (author + ' 等', copyright) if s)
    # 目录中有同名论文和修订版，另外核对长句；图注不参与正文匹配。
    entries = [v for k, v in proof['entries'].items() if k.startswith('B')]
    paragraphs = article.findall('./body//p')
    captions = set(article.findall('./body//fig//p'))
    body = {normalized(text(p)) for p in paragraphs if p not in captions and len(text(p)) >= 140}
    matched = body.intersection(normalized(entry['text']) for entry in entries)
    if len(matched) < 3:
        raise ValueError('PMC 文章与已保存的正文不符')
    figures = {}
    seen_numbers, seen_anchors = set(), set()
    floating = article.findall('./floats-group//fig')
    for node in article.findall('./body//fig') + floating:
        label = text(node.find('label'))
        number = LABEL.fullmatch(label)
        anchor = node.get('id', '')
        caption = text(node.find('caption'))
        images = node.findall('graphic')
        if not number or not caption or len(images) != 1 or not re.fullmatch('[A-Za-z0-9._-]+', anchor):
            continue
        key = 'F' + number[1]
        if key in seen_numbers or anchor in seen_anchors:
            raise ValueError(f'{key} 图号或锚点重复')
        seen_numbers.add(key)
        seen_anchors.add(anchor)
        filename = images[0].get(HREF, '')
        if not GRAPHIC.fullmatch(filename):
            raise ValueError(f'{key} 图片文件名无效')
        if (THIRD_PARTY.search(text(node)) or CREDIT.search(text(node)) or node.find('.//permissions') is not None
                or node.find('.//attrib') is not None):
            continue
        url = proof['url'] + '#' + anchor
        saved = [e for e in entries if e['url'] == url]
        if saved:
            # 导入源可能保留图的 object-id 和替代文字，两种记录都需要完整匹配。
            expected = {normalized(label + caption), normalized(text(node))}
            if len(saved) != 1 or normalized(saved[0]['text']) not in expected:
                continue
        elif node in floating and version in versions:
            # 部分期刊把插图放在正文之外，须有已核对的正文明确引用该图。
            cited = [p for p in paragraphs if p.find(f'.//xref[@ref-type="fig"][@rid="{anchor}"]') is not None]
            if not any(normalized(text(p)) in matched for p in cited):
                continue
        else:
            continue
        figures[key] = {'text': caption, 'url': url, 'credit': credit, 'license': license_url,
                        'image': BUCKET + version + '/' + filename}
    return figures


def download(folder, pid, key, item):
    import generate_index as index

    payload = get(item['image'], 24_000_000)
    fmt, width, height = index._decode_figure_payload(payload)
    suffix = Path(item['image']).suffix
    if fmt != FORMATS[suffix] or not index._figure_dimensions_eligible(width, height):
        raise ValueError(f'{key} 图片格式或尺寸不符')
    result = {**item, 'width': width, 'height': height, 'sha256': sha256(payload).hexdigest()}
    if 'sha256' in item and result != item:
        raise ValueError(f'{key} 原图与记录不一致')
    store_new(folder / f'{pid}-{key}{suffix}', payload)
    return result


def proof_id(proof):
    return sha256(json.dumps(proof, sort_keys=True).encode()).hexdigest()


def collect(pid, proof, store, folder, version, xml, *, imported_version=None):
    selected = article_figures(proof, version, xml, imported_version=imported_version)
    if not selected:
        return {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {k: pool.submit(download, folder, pid, k, item) for k, item in selected.items()}
        figures = {k: task.result() for k, task in jobs.items()}
    catalog = {'doi': proof['doi'], 'url': proof['url'], 'version': proof_id(proof), 'pmc_version': version,
               'xml_sha256': sha256(xml).hexdigest(), 'figures': figures}
    if imported_version is not None:
        catalog['imported_version'] = imported_version
    store_new(store / 'figures' / f'{pid}.xml', xml)
    store_new(store / 'figures' / f'{pid}.json', json.dumps(catalog, ensure_ascii=False, indent=2).encode())
    return figures


def load(pid, proof, store, folder, *, fetch=False):
    pmc = article_id(proof)
    if not pmc:
        return {}
    path = store / 'figures' / f'{pid}.json'
    if not path.exists():
        source = fetch_xml(pmc, proof.get('pmc_version')) if fetch else None
        return collect(pid, proof, store, folder, *source) if source else {}
    catalog = json.loads(path.read_bytes())
    xml = path.with_suffix('.xml').read_bytes()
    if (catalog['doi'] != proof['doi'] or catalog['url'] != proof['url'] or catalog['version'] != proof_id(proof)
            or catalog['xml_sha256'] != sha256(xml).hexdigest()):
        raise ValueError(f'{pid} 原图清单与 PMC 版本不符')
    selected = article_figures(proof, catalog['pmc_version'], xml, imported_version=catalog.get('imported_version'))
    figures = catalog['figures']
    if not figures or selected.keys() != figures.keys():
        raise ValueError(f'{pid} PMC 原图清单不完整')
    for key, expected in selected.items():
        item = figures[key]
        if any(item[name] != value for name, value in expected.items()):
            raise ValueError(f'{key} 图号、出处、图注或署名与 PMC 不符')
        if fetch and not (folder / f"{pid}-{key}{Path(item['image']).suffix}").exists():
            download(folder, pid, key, item)
    return figures
