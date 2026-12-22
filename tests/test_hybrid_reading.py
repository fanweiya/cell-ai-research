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


@pytest.mark.parametrize('fragment', [
    r'<pre data-tex">\min_{c}\;\bigl\lVert y - G(y)c - y^{0}\bigr\rVert_{2}^{2}</pre>',
    r'<pre data-tex]\mathcal{T}=[\mathrm{CMPD}]\oplus\mathrm{tok}(d)</pre>',
    r'<pre>\nabla\mathcal{M}_{\sigma}(y)=G(y)c</pre>',
    r'<pre data-tex>\mathbf{1}[x_{\min}<x_{ij}<x_{\max}]</pre>',
    r'<p>式中 \(\mathcal{H}_{q}^{(t)}\) 是当前候选记忆</p>',
])
def test_detect_unrendered_formulas(fragment):
    with pytest.raises(ValueError, match='data-tex'):
        reading.validate_formulas(BeautifulSoup(fragment, 'html.parser'))


def test_preserve_formula_and_code():
    fragment = r'<pre data-tex="">q = 0.95^{1/k}</pre><pre>ml.training_split(ds, "standard")</pre>'
    doc = BeautifulSoup(fragment, 'html.parser')
    reading.validate_formulas(doc)
    assert str(doc) == fragment


def test_format_subscripts_in_explanations_only():
    fragment = ('<main><p>式中 V_pred 是系统给出的标量，V_GT 是从专家掩膜计算出的标量。</p>'
                '<p>输入是编码器特征 E_i 与解码器特征 D_i</p>'
                '<p>把 `s_code` 交给 `ar_decoder` 得到 `x_params`，<code>Hub.vae_forward</code></p>'
                '<pre data-tex>W_k</pre><p><span data-tex>y_g</span></p></main>')
    doc = BeautifulSoup(fragment, 'html.parser')
    reading.format_subscripts(doc)
    assert [node.text for node in doc.select('sub')] == ['pred', 'GT', 'i', 'i']
    assert doc.select('p')[2].text == '把 `s_code` 交给 `ar_decoder` 得到 `x_params`，Hub.vae_forward'
    assert doc.pre.text == 'W_k' and doc.span.text == 'y_g'


def test_display_math_inside_evidence():
    doc = BeautifulSoup('', 'html.parser')
    label = r'Gaussian, \sigma=25 · BSD68'
    quote = r'Protected, \tau_{w} 0.538 0.423 0.756'
    for tag, text, math in [('caption', label, r'\sigma=25'), ('blockquote', quote, r'\tau_{w}')]:
        element = reading.result_text(doc, tag, text)
        assert element.get_text() == text
        assert element.select_one('span[data-tex]').get_text() == math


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
