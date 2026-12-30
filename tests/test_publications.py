import fcntl
import json
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from generate_index import generate_html
from tools import build_explainer_index, hybrid_reading, paper_evidence, publication_explainers
from tools.publications import homepage_catalog, page_key, publication_links


CATALOG = Path(__file__).parent / 'fixtures' / 'publications'


def test_publication_timeline(tmp_path):
    native = [{
        'arxiv_id': '2609.08696v1',
        'title': 'MorphoOrgaAgent: A Foundation-Model-Based Multi-Agent System for Autonomous Organoid Analysis',
        'published_date': '2026-09-08',
        'discovered_at': '2026-12-16T09:51:10.744532Z',
        'provenance': {'doi': '10.48550/arxiv.2609.08696'},
    }]
    path = tmp_path / 'application-abstracts.json'
    assert homepage_catalog(native, tmp_path, path) == (native, [])
    papers, resources = homepage_catalog(native, CATALOG, path)
    assert 'publication' not in native[0]
    assert len(papers) == 5 and len(resources) == 1
    assert homepage_catalog(papers, CATALOG, path) == (papers, resources)
    page = BeautifulSoup(generate_html(papers, {}, '2026-12-16'), 'html.parser')
    assert page.select_one('main > .collection-info + #emptyResults[hidden] + #list')
    cards = page.select('.card[data-paper-id]')
    assert [c['data-date'] for c in cards] == ['2026-12-02', '2026-12', '2026-09-08', '2026-06-08', '2026']
    assert page.select_one('#monthSelect option[value="2026-12"]').text.endswith('(2)')
    assert all('收录 2026-12-16' in c.get_text() for c in cards)
    assert cards[2]['data-paper-id'] == native[0]['arxiv_id']
    assert cards[2].select_one('.al')['href'] == 'https://arxiv.org/html/2609.08696'
    assert cards[3]['id'] == 'paper-doi:10.1016/j.crmeth.2026.101482'
    assert cards[3].select_one('.al')['href'] == 'https://www.sciencedirect.com/science/article/pii/S2667237526001827'
    assert cards[0].select_one('.al')['href'] == 'https://doi.org/10.34133/csbj.0296'
    assert '划痕' in cards[0].select_one('.tzh').get_text()
    for card in cards:
        key = page_key(card['data-paper-id'])
        target = f'explainers/{key}.html'
        expected = (Path(__file__).parents[1] / target).is_file()
        assert card['data-explainer'] == str(int(expected))
        assert [link['href'] for link in card.select('a.explainer-link')] == ([target] if expected else [])
    assert page.select_one('#monthSelect option[value="2026"]').text.endswith('(1)')
    assert all(card.parent['id'] == 'list' for card in cards)


def test_publication_directory_title(tmp_path):
    books, _ = homepage_catalog([], CATALOG, tmp_path / 'application-abstracts.json')
    book = next(p for p in books if p['paper_id'] == 'doi:10.34133/csbj.0296')
    assert build_explainer_index.translated_title(book, {}) == (
        'InVitroGap：用于自动量化体外划痕实验中划痕闭合程度的开源工具'
    )


def test_publication_keys_and_anchors(tmp_path):
    books, _ = homepage_catalog([], CATALOG, tmp_path / 'application-abstracts.json')
    doi = '10.34133/csbj.0296'
    key = page_key('doi:' + doi)
    assert key == 'doi-f2e9261896358cb200f8f4e0'
    assert page_key('doi:' + doi.upper()) == key
    assert page_key('2609.08696v1') == '2609.08696v1'
    assert len({page_key(book['paper_id']) for book in books}) == len(books)
    assert publication_links(doi) == ('https://doi.org/10.34133/csbj.0296', '../index.html#paper-doi:10.34133/csbj.0296')


def test_doi_pdf_reference_preserves_paper_identity():
    doi = 'https://doi.org/10.63313/jcsft.9101'
    key = 'doi-25deef4671c03b5c175921b4'
    doc = BeautifulSoup('''<header><p class="meta" data-source="P1">Zhuang Wang、Peiwen Yan
        《PM-CResUnet: A Lightweight Multi-Constraint Framework for Cell Segmentation and Counting》
        <a href="https://doi.org/10.63313/jcsft.9101">论文 DOI</a>
        <a href="../index.html#paper-doi:10.63313/jcsft.9101">返回论文列表</a></p></header>''', 'html.parser')
    assert paper_evidence.header_key(doc) == key
    hybrid_reading.add_references(doc, {'P1': {
        'url': doi + '#page=1',
        'text': 'PM-CResUnet: A Lightweight Multi-Constraint Framework for Cell Segmentation and Counting',
    }})
    assert doc.select_one('header details.paper-reference a')['href'] == doi + '#page=1'
    with pytest.raises(ValueError, match='唯一'):
        paper_evidence.header_key(doc)
    assert paper_evidence.header_key(doc, rendered=True) == key
    doc.select_one('.meta').append(copy(doc.select_one('.meta a')))
    with pytest.raises(ValueError, match='唯一'):
        paper_evidence.header_key(doc, rendered=True)
    doc.select_one('.meta a').extract()
    doc.select_one('.meta a[href^="../index.html"]').extract()
    with pytest.raises(ValueError, match='首页论文链接'):
        paper_evidence.header_key(doc, rendered=True)


def test_rejected_header_is_a_failed_paper():
    doc = BeautifulSoup('<header><a href="https://doi.org/10.63313/jcsft.9101">论文 DOI</a></header>', 'html.parser')
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(paper_evidence.header_key, doc)
    assert isinstance(job.exception(), ValueError)
    entry, error = publication_explainers.paper_result(job)
    assert entry is None and 'ValueError' in error and '首页论文链接' in error


@pytest.fixture
def publication_batch(tmp_path, monkeypatch):
    batch = publication_explainers
    agent = batch.agent
    monkeypatch.setattr(batch, 'DAILY', tmp_path)
    monkeypatch.setattr(agent, 'LOCK_PATH', tmp_path / '.agent.lock')
    monkeypatch.setattr(agent, 'AGENT_DIR', tmp_path / 'agent')
    monkeypatch.setattr(agent.B, 'MANIFEST', tmp_path / 'manifest.json')
    monkeypatch.setattr(agent.B, 'EXPLAINERS', tmp_path / 'explainers')
    agent.B.EXPLAINERS.mkdir()
    papers, _ = homepage_catalog([], CATALOG, tmp_path / 'application-abstracts.json')
    ready, states, pages = {}, {}, []
    for paper in papers[:2]:
        key = page_key(paper['paper_id'])
        page = agent.AGENT_DIR / key / 'out' / f'{key}.html'
        page.parent.mkdir(parents=True)
        page.write_text(generate_html([paper], {}, '2026-12-16'), encoding='utf-8')
        ready[key] = ({'doi': paper['publication']['doi'], 'bytes': page.stat().st_size}, None)
        states[key] = {'status': 'checked'}
        pages.append(page)
    return ready, states, pages


@pytest.mark.parametrize('failure,expected', [
    ('conflict', 'FileExistsError'),
    ('missing', 'FileNotFoundError'),
    ('occupied', 'FileExistsError'),
])
def test_save_failure_does_not_block_next_page(publication_batch, failure, expected):
    ready, states, (first, second) = publication_batch
    batch = publication_explainers
    agent = batch.agent
    dest = agent.B.EXPLAINERS / first.name
    original = first.read_bytes()
    if failure == 'conflict':
        dest.write_bytes(second.read_bytes())
    elif failure == 'missing':
        first.rename(first.with_suffix('.moved'))
    else:
        dest.symlink_to('unavailable.html')
    later_entry = ready[second.stem][0]
    batch.publish_ready(ready, states)
    manifest = json.loads(agent.B.MANIFEST.read_bytes())
    assert not ready and batch.counts(states) == {'failed': 1, 'done': 1}
    assert states[first.stem]['status'] == 'failed'
    assert manifest['entries'] == {second.stem: later_entry}
    assert set(manifest['failures']) == {first.stem}
    assert expected in manifest['failures'][first.stem]['error']
    assert (dest.parent / second.name).read_bytes() == second.read_bytes()
    assert (batch.DAILY / '.site-update-pending.json').is_file()
    if failure == 'conflict':
        assert dest.read_bytes() == second.read_bytes() and first.read_bytes() == original
    elif failure == 'missing':
        assert not dest.exists()
    else:
        assert dest.is_symlink() and first.read_bytes() == original
    assert set(dest.parent.iterdir()) <= {dest, dest.parent / second.name}


def test_conflict_preserves_manifest_and_identical_retry_reuses_page(publication_batch):
    ready, states, (first, second) = publication_batch
    batch = publication_explainers
    agent = batch.agent
    pending = batch.DAILY / '.site-update-pending.json'
    dest = agent.B.EXPLAINERS / first.name
    dest.write_bytes(first.read_bytes())
    inode = dest.stat().st_ino
    previous = ready[first.stem][0]
    agent.write_manifest(first.stem, previous, None)
    first.write_bytes(second.read_bytes())
    ready.pop(second.stem)
    ready[first.stem] = ({**previous, 'bytes': first.stat().st_size}, None)
    batch.publish_ready(ready, states)
    manifest = json.loads(agent.B.MANIFEST.read_bytes())
    assert manifest['entries'][first.stem] == previous and first.stem in manifest['failures']
    assert not pending.exists() and not ready
    first.write_bytes(dest.read_bytes())
    ready[first.stem] = (previous, None)
    batch.publish_ready(ready, states)
    assert dest.stat().st_ino == inode
    assert not json.loads(agent.B.MANIFEST.read_bytes())['failures']
    assert states[first.stem]['status'] == 'done' and not ready


@pytest.mark.parametrize('lock_name', ['.daily.lock', '.agent.lock'])
def test_busy_lock_preserves_ready_pages(publication_batch, lock_name):
    ready, states, pages = publication_batch
    batch = publication_explainers
    with (batch.DAILY / lock_name).open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        batch.publish_ready(ready, states)
    assert list(ready) == [page.stem for page in pages]
    assert batch.counts(states) == {'checked': 2}
    assert not batch.agent.B.MANIFEST.exists() and not any(batch.agent.B.EXPLAINERS.iterdir())


def test_manifest_failure_stops_publication_before_dequeue(publication_batch):
    ready, states, pages = publication_batch
    batch = publication_explainers
    batch.agent.B.MANIFEST.mkdir()
    with pytest.raises(IsADirectoryError):
        batch.publish_ready(ready, states)
    assert list(ready) == [page.stem for page in pages]
    assert batch.counts(states) == {'checked': 2}
    assert not (batch.agent.B.EXPLAINERS / pages[1].name).exists()


def test_pending_marker_failure_keeps_only_unregistered_pages(publication_batch):
    ready, states, (first, second) = publication_batch
    batch = publication_explainers
    pending = batch.DAILY / '.site-update-pending.json'
    pending.mkdir()
    first.rename(first.with_suffix('.moved'))
    with pytest.raises(IsADirectoryError):
        batch.publish_ready(ready, states)
    assert list(ready) == [second.stem]
    assert states[first.stem]['status'] == 'failed' and states[second.stem]['status'] == 'checked'
    pending.rmdir()
    batch.publish_ready(ready, states)
    manifest = json.loads(batch.agent.B.MANIFEST.read_bytes())
    assert set(manifest['failures']) == {first.stem} and set(manifest['entries']) == {second.stem}
    assert not ready and states[second.stem]['status'] == 'done' and pending.is_file()


def test_link_cache_availability_requires_real_booleans():
    assert build_explainer_index.html_availability({
        '2607.04740': {'html_available': True},
        '2607.08297': {'html_available': False},
    }) == {'2607.04740': True, '2607.08297': False}
    for bad in ('false', 'true', 0, 1, None):
        with pytest.raises(ValueError, match='html_available'):
            build_explainer_index.html_availability({'2607.04740': {'html_available': bad}})
    with pytest.raises(ValueError, match='html_available'):
        build_explainer_index.html_availability({'2607.04740': {}})
