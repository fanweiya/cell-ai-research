from __future__ import annotations

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

LICENSE = re.compile(r'https://creativecommons\.org/licenses/(by(?:-nc)?(?:-nd)?)/4\.0/')
ARTICLE = re.compile(r'https://www\.nature\.com/articles/(s[0-9a-z-]+)(?:_reference)?\.pdf')
THIRD_PARTY = re.compile(r'©|copyright|with permission|reproduced (?:from|by)|credit:|licen[cs]ed|courtesy of|adapted from', re.I)


def article_url(proof):
    match = ARTICLE.fullmatch(proof['url'])
    if not match:
        return None
    if proof['doi'].casefold() != '10.1038/' + match[1]:
        raise ValueError('Nature 正文地址与 DOI 不符')
    return f'https://www.nature.com/articles/{match[1]}'


def text(node):
    return ' '.join(node.get_text(' ', strip=True).split())


def normalized(value):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', value).casefold())


def check_captions(proof, figures):
    # PDF 连字符和换行会改变词间空格，核对图号和完整图注。
    pages = [normalized(entry['text']) for key, entry in proof['entries'].items() if key.startswith('P')]
    for key, item in figures.items():
        caption = normalized(item['text'])
        markers = (f'fig{key[1:]}{caption}', f'figure{key[1:]}{caption}')
        if not caption or not any(mark in page for page in pages for mark in markers):
            raise ValueError(f'{key} 图号或图注与 PDF 正文不符')


def article_figures(doc, proof):
    article = article_url(proof)
    canonical = [node.get('href') for node in doc.select('link[rel~=canonical]')]
    dois = [node.get('content') for node in doc.select('meta[name=citation_doi]')]
    if not article or dois != [proof['doi']]:
        raise ValueError('Nature 页面与论文版本不一致')
    downloads = {urljoin(article, a.get('href', '')) for a in doc.select('a[data-test=download-pdf]')}
    if canonical != [article]:
        # 部分预发表文章以 PDF 为规范地址，网页仅提供同篇预发表稿的下载入口。
        pdf = article + '.pdf'
        citations = [node.get('content') for node in doc.select('meta[name=citation_pdf_url]')]
        if (canonical == citations == [pdf] and proof['url'] == article + '_reference.pdf'
                and downloads == {proof['url']} and not doc.find('figure')):
            return {}
        raise ValueError('Nature 页面与论文版本不一致')
    if proof['url'] not in downloads:
        raise ValueError('Nature 页面与论文版本不一致')
    link = doc.select_one('#rightslink-content a[rel=license][href]')
    license_url = link['href'].replace('http://', 'https://', 1) if link else ''
    if not LICENSE.fullmatch(license_url):
        return {}
    author = doc.select_one('[data-test=author-name]')
    rights = doc.select_one('meta[name="dc.rights"][content]')
    if not author or not text(author) or not rights or not rights['content'].strip():
        raise ValueError('Nature 论文缺少作者或版权说明')
    figures = {}
    for header in doc.select('article figure figcaption [id^=Fig]'):
        number = header['id'].removeprefix('Fig')
        if not re.fullmatch('[1-9][0-9]*', number):
            continue
        fig = header.find_parent('figure')
        if THIRD_PARTY.search(text(fig)):
            continue
        key = 'F' + number
        url = f'{article}/figures/{number}'
        if key in figures or not any(urljoin(article, a['href']) == url for a in fig.select('a[href]')):
            raise ValueError(f'{key} 图号或原图链接不符')
        caption = fig.select_one('[data-test=bottom-caption]')
        if not caption or not text(caption):
            raise ValueError(f'{key} 缺少图注')
        figures[key] = {'text': text(caption), 'url': url, 'license': license_url,
                        'credit': f"© {rights['content']} · {text(author)} 等"}
    check_captions(proof, figures)
    return figures


def check_image_url(doi, key, url):
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.netloc != 'media.springernature.com' or parts.query or parts.fragment
            or not re.fullmatch(r'F[1-9][0-9]*', key) or not re.fullmatch(
                rf'/full/springer-static/image/art:{re.escape(doi)}/'
                rf'MediaObjects/[a-zA-Z0-9_-]+_Fig{key[1:]}_HTML\.(?:png|jpe?g)', unquote(parts.path))):
        raise ValueError(f'{key} 高清原图地址与论文不符')


def figure_image(doc, proof, key, item):
    article = article_url(proof)
    back = doc.select_one('figure a[data-test=back-link][href]')
    images = doc.select('figure img[src]')
    caption = doc.select_one('figure [data-test=bottom-caption]')
    if (not back or urljoin(article, back['href']) != f'{article}#Fig{key[1:]}' or len(images) != 1
            or THIRD_PARTY.search(text(back.find_parent('figure')))
            or not caption or text(caption) != item['text']):
        raise ValueError(f'{key} 原图页与论文图注或图号不符')
    image = urljoin(article, images[0]['src'])
    check_image_url(proof['doi'], key, image)
    return image


def request_html(url):
    response = requests.get(url, timeout=35)
    response.raise_for_status()
    if response.status_code != 200 or urlsplit(response.url)[:3] != urlsplit(url)[:3]:
        raise ValueError('Nature 未返回对应的论文页面')
    return BeautifulSoup(response.content.decode('utf-8'), 'html.parser')


def store_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix='.pending') as stage:
        stage.write(data)
        stage.flush()
        try:
            path.hardlink_to(stage.name)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != data:
                raise


def download(proof, key, item, folder, pid):
    import generate_index as index

    image = figure_image(request_html(item['url']), proof, key, item)
    response = requests.get(image, timeout=60, allow_redirects=False)
    response.raise_for_status()
    payload = response.content
    fmt, width, height = index._decode_figure_payload(payload)
    suffix = Path(image).suffix
    if response.status_code != 200 or fmt != {'.png': 'PNG', '.jpeg': 'JPEG', '.jpg': 'JPEG'}[suffix]:
        raise ValueError(f'{key} 图片格式不符')
    metadata = {**item, 'image': image, 'sha256': sha256(payload).hexdigest(), 'width': width, 'height': height}
    if 'sha256' in item and metadata != item:
        raise ValueError(f'{key} 重新下载的原图与清单不符')
    store_new(folder / f'{pid}-{key}{suffix}', payload)
    return metadata


def load(pid, proof, store, folder, *, fetch=False):
    article = article_url(proof)
    if not article:
        return {}
    path = store / 'figures' / f'{pid}.json'
    version = sha256(json.dumps(proof, sort_keys=True).encode()).hexdigest()
    if not path.exists():
        if not fetch:
            return {}
        selected = article_figures(request_html(article), proof)
        if not selected:
            return {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {key: pool.submit(download, proof, key, item, folder, pid) for key, item in selected.items()}
            figures = {key: job.result() for key, job in jobs.items()}
        data = {'doi': proof['doi'], 'url': proof['url'], 'version': version, 'figures': figures}
        store_new(path, json.dumps(data, ensure_ascii=False, indent=2).encode())
    data = json.loads(path.read_text(encoding='utf-8'))
    if data['doi'] != proof['doi'] or data['url'] != proof['url'] or data['version'] != version or not data['figures']:
        raise ValueError(f'{pid} 原图清单与论文版本不一致')
    check_captions(proof, data['figures'])
    for key, item in data['figures'].items():
        check_image_url(proof['doi'], key, item['image'])
        if (item['url'] != f'{article}/figures/{key[1:]}' or not item['text'].strip()
                or THIRD_PARTY.search(item['text']) or not item['credit'].strip() or not LICENSE.fullmatch(item['license'])):
            raise ValueError(f'{key} 原图出处或授权不符')
        if fetch and not (folder / f"{pid}-{key}{Path(item['image']).suffix}").exists():
            download(proof, key, item, folder, pid)
    return data['figures']


def original(folder, pid, key, item):
    import generate_index as index

    if not re.fullmatch('doi-[0-9a-f]{24}', pid) or not re.fullmatch('F[1-9][0-9]*', key):
        raise ValueError('原图文件编号无效')
    path = folder / f"{pid}-{key}{Path(item['image']).suffix}"
    payload = path.read_bytes()
    if path.is_symlink() or sha256(payload).hexdigest() != item['sha256']:
        raise ValueError(f'{key} 原图内容与清单不符')
    if index._decode_figure_payload(payload)[1:] != (item['width'], item['height']):
        raise ValueError(f'{key} 原图尺寸与清单不符')
    return path
