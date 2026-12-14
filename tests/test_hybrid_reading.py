from decimal import Decimal

import pytest
from bs4 import BeautifulSoup

from tools import hybrid_reading as reading
from tools import paper_evidence


# arXiv 2612.14557v1 表 3，保留分组表头及两个方法的原始单元格。
TABLE = '''<table>
<tr><th></th><th colspan="3">MoNuSeg</th><th colspan="3">PanNuke</th><th colspan="3">PUMA</th></tr>
<tr><th>Method</th><th>AJI</th><th>F1</th><th>PQ</th><th>AJI</th><th>F1</th><th>PQ</th><th>AJI</th><th>F1</th><th>PQ</th></tr>
<tr><td>PathSegmentor (structured) [ 6 ]</td><td>.414</td><td>.516</td><td>.380</td><td>.331</td><td>.427</td><td>.314</td><td>.305</td><td>.337</td><td>.257</td></tr>
<tr><td>PathClick (ours)</td><td>.555</td><td>.702</td><td>.524</td><td>.562</td><td>.679</td><td>.545</td><td>.618</td><td>.751</td><td>.600</td></tr>
</table>'''
ROWS = paper_evidence.rows_of(BeautifulSoup(TABLE, 'html.parser').table)


@pytest.mark.parametrize('dataset,col,value,delta', [
    ('MoNuSeg', 3, '0.702', '0.186'), ('PanNuke', 6, '0.679', '0.252'), ('PUMA', 9, '0.751', '0.414'),
])
def test_table3_f1(dataset, col, value, delta):
    heading, values = reading.column_data(ROWS, col, [3, 4], 'F1', dataset)
    assert heading == [dataset, 'F1']
    assert values[1][1] == Decimal(value)
    assert values[1][1] - values[0][1] == Decimal(delta)


@pytest.mark.parametrize('col', [2, 5, 6, 8, 0, 11])
def test_reject_different_metric_or_group(col):
    with pytest.raises(ValueError):
        reading.column_data(ROWS, col, [3, 4], 'F1', 'MoNuSeg')


@pytest.mark.parametrize('rows', [[3], [3, 3], [0, 3], [2, 3], [3, 5]])
def test_reject_missing_or_repeated_observations(rows):
    with pytest.raises(ValueError):
        reading.column_data(ROWS, 3, rows, 'F1', 'MoNuSeg')


@pytest.mark.parametrize('metric,dataset', [
    (None, None), ('F1', None), (None, 'MoNuSeg'), ('MoNuSeg', 'F1'), ('F1', 'F1'),
])
def test_require_group_and_metric(metric, dataset):
    with pytest.raises(ValueError):
        reading.column_data(ROWS, 3, [3, 4], metric, dataset)


def test_experiment_values_and_acquisition_units():
    assert not reading.manual_score('0.25 μm')
    assert not reading.manual_score('预测核与人工标注按交并比 IoU 0.5 的门槛一对一匹配。')
    assert not reading.manual_score('预测核与标注核以 IoU 0.5 为门槛进行一对一匹配。')
    assert reading.manual_score('以 IoU 0.5 为门槛，对象 F1 为 0.702。')
    assert not reading.manual_score('删除专家最终结果中 20% 到 80% 的实例')
    assert reading.manual_score('对象 F1 为 70.2%')
    assert reading.manual_score('对象 F1 为 0.555')


def test_table7_metric_first():
    rows = [
        ['', r'Object F1 \uparrow', r'Object F1 \uparrow'],
        ['Training recipe', 'MoNuSeg', 'PanNuke'],
        ['+ coverage-aware improvement', '.712', '.645'],
        ['- partial states', '.642', '.601'],
    ]
    headers, values = reading.column_data(rows, 2, [4, 3], r'Object F1 \uparrow', 'MoNuSeg')
    assert reading.display_heading(headers[0]) == 'Object F1 ↑'
    assert values[1][1] - values[0][1] == Decimal('0.070')


@pytest.mark.parametrize('key,location', [
    ('S4.T3', '表 3'), ('S1.F1', '图 1'), ('S3.E1', '式 1'), ('S4.SS1.SSS0.Px2.p1', '§4.1'),
])
def test_nearby_source_location(key, location):
    assert reading.source_label(key) == location


def test_openpaper_lesson():
    from tools import agent_explainers

    prompt = agent_explainers.B.lesson_prompt()
    assert 'Paper analysis and evidence ledger' in prompt
    assert 'Teaching narrative' in prompt
    assert paper_evidence.PROFILE == 'openpaper-v1'
    assert f'data-reading="{paper_evidence.PROFILE}"' in prompt
    assert all(f'{sid}/{role}' in prompt for sid, role, _ in reading.LESSON)
    assert all(marker in prompt for marker in ('data-replay', 'data-quiz-question', 'data-original', 'data-compare', 've-svg'))
