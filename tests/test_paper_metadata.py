import json
from datetime import timedelta
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
import pytest

import generate_index
import text_render
import verified_daily as daily
from tools import build_explainer_index as directory
from tools.agent_explainers import B as explainers


FIXTURES = Path(__file__).parent / 'fixtures'


def test_offline_arxiv_availability():
    status = generate_index.refresh_arxiv_link_status([], offline=True)
    assert status['2607.07651'] is False
    assert status['2607.04740'] is True


@pytest.mark.parametrize('pid, kind', [('2607.07651v1', 'pdf'), ('2607.04740v1', 'html')])
def test_explainer_fulltext_keeps_version_and_other_links(pid, kind):
    status = generate_index.refresh_arxiv_link_status([], offline=True)
    original = f'https://arxiv.org/abs/{pid}'
    source = (
        f'<header>\n<p class="meta">arXiv {pid} · <a href="{original}">原文</a> · '
        f'<a href="../index.html#paper-{pid}">返回论文索引</a></p></header>'
        f'<footer><a href="{original}">arXiv</a></footer>'
    )
    updated = directory.with_fulltext_link(source, status, pid)
    assert updated == source.replace(original, f'https://arxiv.org/{kind}/{pid}', 1)
    assert directory.with_fulltext_link(updated, status, pid) == updated


def test_rolling_query_covers_a_full_week_and_paginates():
    stamp = daily.parse_date('2026-12-14T09:20:19+08:00')
    first = parse_qs(urlsplit(daily.submission_url(stamp, 0)).query)
    assert first['search_query'] == [daily.ARXIV_QUERY + ' AND submittedDate:[202612070120 TO 202612140120]']
    assert first['sortBy'] == ['submittedDate']
    assert first['sortOrder'] == ['descending']
    second = parse_qs(urlsplit(daily.submission_url(stamp, 500)).query)
    assert second['start'] == ['500']
    assert first['search_query'] == second['search_query']


def test_arxiv_throttle_waits_for_retry_after_in_both_http_formats():
    now = daily.parse_date('2026-12-24T01:20:50Z')
    resume = format_datetime(now + timedelta(seconds=90), usegmt=True)
    assert daily.feed_retry_delay(429, 0, '90', now) == 90
    assert daily.feed_retry_delay(429, 0, resume, now) == 90
    assert daily.feed_retry_delay(503, 1, '5', now) == 60
    assert daily.feed_retry_delay(429, 0, '3600', now) > daily.FEED_BUDGET


def test_arxiv_retries_are_bounded_and_only_for_transient_errors():
    now = daily.parse_date('2026-12-24T01:20:50Z')
    assert [daily.feed_retry_delay(429, i, None, now) for i in range(5)] == [30, 60, 120, 180, None]
    assert daily.feed_retry_delay(400, 0, None, now) is None
    assert daily.feed_retry_delay(403, 0, '90', now) is None
    assert daily.feed_retry_delay(None, 0, None, now) == 30
    assert daily.FEED_INTERVAL >= 3


def test_only_missing_first_announcements_need_an_additional_lookup():
    candidates = daily.parse_rss((FIXTURES / 'arxiv_announcements.xml').read_text(encoding='utf-8'))
    records = daily.parse_feed((FIXTURES / 'arxiv_submissions.xml').read_text(encoding='utf-8'))
    assert daily.missing_announcements(candidates, []) == ['2612.17503']
    assert daily.missing_announcements(candidates, records) == []
    assert candidates[0]['announced_date'] == '2026-12-14'
    assert candidates[1]['announce_type'] == 'replace-cross'


def test_card_distinguishes_submission_from_local_collection_date():
    entries = daily.parse_feed((FIXTURES / 'arxiv_submissions.xml').read_text(encoding='utf-8'))
    paper = daily.make_record(entries[0], {}, daily.parse_date('2026-12-14T01:20:19Z'), None, None)
    page = BeautifulSoup(generate_index.generate_html([paper], {}, '2026-12-14 09:51'), 'html.parser')
    assert page.select_one('.card')['data-date'] == '2026-12-10'
    assert '首次提交 2026-12-10' in page.select_one('.cd').get_text()
    assert '收录 2026-12-14' in page.select_one('.cd').get_text()
    assert '2026-12-14' in page.select_one('.collection-info').text


def test_new_paper_has_original_abstract_before_translation():
    entry = daily.parse_feed((FIXTURES / 'arxiv_submissions.xml').read_text(encoding='utf-8'))[0]
    paper = daily.make_record(entry, {}, daily.parse_date('2026-12-14T01:20:19Z'), None, None)
    pack = explainers.build_pack(paper['arxiv_id'], paper, {}, {}, {})
    assert '【英文摘要】\n' + entry['abstract'] in pack
    assert '首次提交：2026-12-10' in pack


def test_excluded_paper_absent_from_cards_counts_and_copilot():
    records = [
        {'arxiv_id': '2607.07240v1', 'published_date': '2026-07-08', 'relevance': 'failed',
         'title': 'An Edge-aware Prompt-enhanced SAM for Ultrasound Image Segmentation'},
        {'arxiv_id': '2612.14557v1', 'published_date': '2026-12-09', 'relevance': 'passed',
         'title': 'PathClick: Segmenting Every Instance in Pathology Images by Learning Where to Click'},
    ]
    html = generate_index.generate_html(records, {}, '2026-12-15 09:21')
    doc = BeautifulSoup(html, 'html.parser')
    assert [card['data-paper-id'] for card in doc.select('.card[data-paper-id]')] == ['2612.14557v1']
    assert doc.select_one('.fbtn.active').text == '全部 (1)'
    assert '2607.07240v1' not in html
    assert '2026年07月' not in html
    assert len(records) == 2


def test_rss_announcements_require_atom_submission_dates():
    candidates = daily.parse_rss((FIXTURES / 'arxiv_announcements.xml').read_text(encoding='utf-8'))
    assert len(candidates) == 2
    assert all('published' not in c and 'updated' not in c for c in candidates)
    ids = [c['base_id'] for c in candidates]
    xml = (FIXTURES / 'arxiv_submissions.xml').read_text(encoding='utf-8')
    records = daily.verified_id_entries(ids, xml)
    assert [r['base_id'] for r in records] == ids
    assert records[0]['published'] == '2026-12-10T06:51:26Z'
    assert records[1]['published'] == '2026-05-31T02:13:04Z'
    assert records[1]['updated'] == '2026-12-11T12:01:31Z'
    record = daily.make_record(records[1], {}, daily.parse_date(records[1]['updated']), None, None)
    assert record['published_date'] == '2026-05-31'
    with pytest.raises(ValueError, match='编号'):
        daily.verified_id_entries([*ids, '2603.19802'], xml)
    with pytest.raises(ValueError, match='编号'):
        daily.verified_id_entries(ids[:1], xml)


def test_muclass_titles_are_searchable_as_displayed():
    pid = '2603.19802'
    title = r'$\mu$Class: Object-aware Classification with Vision Foundation Models in Biomedical Imaging'
    zh = r'$\mu$Class：基于视觉基础模型的生物医学图像目标感知分类方法'
    paper = {'arxiv_id': pid, 'title': title, 'published_date': '2026-03-20'}
    page = generate_index.generate_html([paper], {pid: {'title_zh': zh}}, '2026-12-14 09:51')
    doc = BeautifulSoup(page, 'html.parser')
    card = doc.select_one('.card[data-paper-id="2603.19802"]')
    assert card.select_one('.tzh').text == zh.replace(r'$\mu$', 'μ')
    assert card.select_one('.ten').text == title.replace(r'$\mu$', 'μ')
    assert card['data-date'] == card.select_one('.date').text == '2026-03-20'
    assert 'μClass' in card.select_one('.ai-read-btn')['aria-label']
    data = next(s.string for s in doc.select('script') if 'const PAPERS_DB = ' in (s.string or ''))
    rows, _ = json.JSONDecoder().raw_decode(data.partition('const PAPERS_DB = ')[2])
    assert rows[0]['title_en'] == card.select_one('.ten').text
    assert rows[0]['title_zh'] == card.select_one('.tzh').text


@pytest.mark.parametrize(('original', 'expected'), [
    (r'CT-$\Delta$Bench', 'CT-ΔBench'), (r'$\varepsilon$-SegFormer', 'ε-SegFormer'),
    ('M$^3$-Gen', 'M³-Gen'), ('I$^2$-Med', 'I²-Med'), ('$ε$-Seg++', 'ε-Seg++'),
    (r'Schr\"odinger', 'Schrödinger'), (r"Cram\'er-Rao", 'Cramér-Rao'), ('H&E', 'H&E'),
    (r"C{\'e}dric", 'Cédric'), (r'Bj{\o}rn', 'Bjørn'), (r'{\AA}se', 'Åse'),
])
def test_title_text(original, expected):
    assert text_render.title_text(original) == expected


def test_explainer_date_changes_only_in_the_header():
    original = '<p class="eyebrow">图解 · 分类/组织病理 · 2026-12-09</p>'
    corrected = directory.with_published_date(original, '2026-03-20')
    assert corrected == '<p class="eyebrow">图解 · 分类/组织病理 · 2026-03-20</p>'
    assert directory.with_published_date(corrected, '2026-03-20') == corrected
    multi = '<p class="eyebrow">图解 · 检测与分类 · 组织病理 · 2026-08-11</p>'
    assert directory.with_published_date(multi, '2026-08-11') == multi
