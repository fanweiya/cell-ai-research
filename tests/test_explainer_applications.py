import json
from pathlib import Path

import pytest

from tools.build_explainer_index import publication_titles
from tools.explainer_applications import application_methods, applications_for
from tools.publications import homepage_catalog


@pytest.mark.parametrize('prefix, expected, absent', [
    ('SpheroQuaNNt:', {'organoid', 'tumor-sphere'}, {'eb'}),
    ('Hybrid Deep Learning', {'organoid', 'eb'}, {'tumor-sphere'}),
    ('Prospective Assessment of Embryoid Body', {'eb'}, {'organoid', 'tumor-sphere'}),
    ('A Classifier for Patient-Derived Colorectal Tumoroid', {'organoid', 'drug'}, {'tumor-sphere'}),
    ('Non-invasive quantification of viability in liver spheroids', {'spheroid', 'viability'}, {'tumor-sphere'}),
    ('InVitroGap:', {'scratch'}, {'tracking'}),
    ('A novel approach for automated counting of tumor cell colonies', {'clone'}, {'tumor-sphere', 'count'}),
    ('PM-CResUnet:', {'count', 'segmentation'}, {'clone'}),
])
def test_application_by_original_title(prefix, expected, absent):
    title, = (title for title in publication_titles() if title.startswith(prefix))
    result = applications_for({'title': title}, publication_titles()[title], '')
    assert expected.issubset(result)
    assert absent.isdisjoint(result)
    assert len(result) == len(set(result))


def test_application_catalog_and_arxiv_are_merged_once(tmp_path):
    catalog = Path(__file__).parent / 'fixtures/publications'
    books, _ = homepage_catalog([], catalog, tmp_path / 'application-abstracts.json')
    assert [(p['publication']['topic'], applications_for(p, '', '')) for p in books] == [
        ('划痕与细胞迁移', ['scratch']), ('生物文献与知识库 RAG', []),
        ('类器官', ['organoid']), ('类器官', ['organoid']), ('生物文献与知识库 RAG', []),
    ]


def test_application_evidence_outside_title():
    translations = json.loads((Path(__file__).parents[1] / 'data/translations.json').read_bytes())
    for pid, expected in [('2608.29253v1', 'organoid'), ('2611.01850v1', 'confluence')]:
        tr = translations[pid]
        assert expected in applications_for({'arxiv_id': pid, 'title': tr['title_zh']}, '', '', tr['abstract_zh'])
    title = 'Fast learning-free organoid quantification and tracking with OrganoSeg2'
    paper = {'paper_id': 'doi:10.1038/s41598-026-37526-7', 'title': title}
    assert {'organoid', 'tumor-sphere', 'eb'}.issubset(applications_for(paper, '', ''))
    assert 'confluence' in applications_for({'title': 'Biological Congruence: Evaluating Microscopy Generation Across Representations'},
                                           '', 'LIVECell 上密度与汇合度四处吻合，形态学四处都不吻合。')


def test_anatomical_organs_and_training_from_scratch_are_not_assays():
    paper = {'title': 'Semantic Class Distribution Learning for Debiasing Semi-Supervised Medical Image Segmentation'}
    assert applications_for(paper, '', '半监督分割只有少量像素带标注，头类器官占住绝大多数前景体素，尾类的嵌入被挤到一边。') == []
    paper = {'title': 'UCell: rethinking generalizability and scaling of bio-medical vision models',
             'abstract': 'can be trained from scratch using only a set of'}
    assert 'scratch' not in applications_for(paper, '', '')


def test_methods_within_application_groups():
    titles = publication_titles()
    for prefix, app, methods in [('Organotchi:', 'organoid', ['分割', '追踪']),
                                 ('Hybrid Deep Learning', 'eb', ['分割']),
                                 ('PM-CResUnet:', 'count', ['分割'])]:
        title, = (title for title in titles if title.startswith(prefix))
        paper = {'title': title}
        apps = applications_for(paper, titles[title], '')
        assert app in apps
        assert application_methods(paper, titles[title], apps) == methods


def test_nucleus_segmentation_is_not_whole_cell_segmentation():
    translations = json.loads((Path(__file__).parents[1] / 'data/translations.json').read_bytes())
    tr = translations['2607.27835v1']
    assert 'segmentation' not in applications_for({'title': tr['title_zh']}, '', '', tr['abstract_zh'])
