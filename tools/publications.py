import hashlib
import json
import re
from datetime import date
from pathlib import Path


def _doi(value):
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', (value or '').strip().casefold())


def publication_links(value):
    doi = _doi(value)
    if not re.fullmatch(r'10\.\d{4,9}/[\w.\-/:]+', doi):
        raise ValueError(f'无效的出版编号：{doi}')
    return f'https://doi.org/{doi}', f'../index.html#paper-doi:{doi}'


def page_key(paper_id):
    if not paper_id.startswith('doi:'):
        return paper_id
    url, _ = publication_links(paper_id)
    doi = url.removeprefix('https://doi.org/')
    return 'doi-' + hashlib.sha256(doi.encode()).hexdigest()[:24]


def explainer_key(paper):
    return page_key(paper.get('arxiv_id') or paper['paper_id'])


def _keys(paper):
    doi = _doi(paper.get('doi') or (paper.get('provenance') or {}).get('doi'))
    arxiv = re.sub(r'v\d+$', '', paper.get('arxiv_id') or '')
    title = re.sub(r'\W+', '', (paper.get('title') or '').casefold())
    return [(kind, value) for kind, value in [('arxiv', arxiv), ('doi', doi), ('title', title)] if value]


def _validate(row):
    doi = _doi(row['doi'])
    canonical, _ = publication_links(doi)
    link = row['url']
    if not (link.casefold() == canonical
            or re.fullmatch(r'https://www\.sciencedirect\.com/science/article/pii/S\d+', link)
            or re.fullmatch(r'https://arxiv\.org/abs/\d{4}\.\d{4,5}(?:v\d+)?', link)):
        raise ValueError(f'原文链接与出版记录不符：{doi}')
    if row.get('project_url') and not row['project_url'].startswith('https://github.com/'):
        raise ValueError(f'无效的项目链接：{doi}')
    # 仅用于核验日期，显示和排序均保留来源提供的精度。
    stamp = row['date']
    date.fromisoformat(stamp + {4: '-01-01', 7: '-01', 10: ''}[len(stamp)])
    return doi


def homepage_catalog(papers, directory: Path, abstract_path: Path):
    # 首页独立合并题录，保留原库的论文编号、分析状态与首次提交日期。
    result = [dict(p) for p in papers]
    index = {key: p for p in result for key in _keys(p)}
    resources: dict[str, dict] = {}
    abstracts = json.loads(abstract_path.read_text(encoding='utf-8')) if abstract_path.exists() else {}
    for path in sorted(directory.glob('cell-applications-*.json')):
        catalog = json.loads(path.read_text(encoding='utf-8'))
        collected = date.fromisoformat(catalog['end']).isoformat()
        for row in catalog['papers']:
            doi = _validate(row)
            keys = _keys(row)
            match = next((index[key] for key in keys if key in index), None)
            if match is None:
                match = {
                    'paper_id': f'doi:{doi}', 'title': row['title'], 'authors': row['authors'],
                    'published_date': row['date'], 'discovered_at': collected,
                    'abstract': abstracts.get(doi, ''), 'task_type': [row['topic'], row['type']],
                }
                result.append(match)
            match.setdefault('publication', row)
            for key in keys:
                index.setdefault(key, match)
        for row in catalog.get('resources', []):
            resources.setdefault(_validate(row), row)
    return result, sorted(resources.values(), key=lambda row: row['date'], reverse=True)
