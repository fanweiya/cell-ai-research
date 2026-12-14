const {test} = require('node:test');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const {JSDOM} = require('jsdom');

// 取自 SpikeDet 和 Pic2Spec 的评分记录，分别覆盖证据不足与四项完整的情况。
const papers = [
  {
    arxiv_id: '2612.14713v1', published_date: '2026-12-09',
    title: 'Unleashing SNNs for Object Detection with Time-Modulated Neuron and Dual-Stream Spiking Attention',
    jev_evaluation: {
      scores: {methodological_novelty: 6.87, technical_soundness: 5.14, biological_utility: 2.42, reproducibility_readiness: null},
      confidences: {methodological_novelty: 0.88, technical_soundness: 0.63, biological_utility: 0.42, reproducibility_readiness: null},
      evidence_sufficiency: {methodological_novelty: true, technical_soundness: true, biological_utility: true, reproducibility_readiness: false},
      abstract_preliminary_score: 4.87, composite_priority: null,
    },
  },
  {
    arxiv_id: '2607.07651v1', published_date: '2026-07-08',
    title: 'Pic2Spec: Generative Modeling Reconstructs Single Cell Raman Fingerprints from Brightfield Images',
    jev_evaluation: {
      scores: {methodological_novelty: 6.42, technical_soundness: 2.77, biological_utility: 7.33, reproducibility_readiness: 2.26},
      confidences: {methodological_novelty: 0.72, technical_soundness: 0.72, biological_utility: 0.65, reproducibility_readiness: 0.85},
      composite_priority: 5.11,
    },
  },
];

function scoreRows(t, paper) {
  const html = execFileSync(process.env.PYTHON || 'python3', ['-c',
    'import json, sys, generate_index; print(generate_index.generate_html([json.load(sys.stdin)], {}, "2026-12-14 15:21"))',
  ], {cwd: path.resolve(__dirname, '..'), input: JSON.stringify(paper), encoding: 'utf8', env: {...process.env, PYTHONPATH: ''}});
  const {window} = new JSDOM(html);
  t.after(() => window.close());
  const details = window.document.querySelector('.paper-details');
  const template = details.querySelector('template');
  template.replaceWith(template.content.cloneNode(true));
  details.open = true;
  const rows = Array.from(details.querySelectorAll('.jev-row'));
  assert.equal(rows.length, 4);
  return rows.map(row => {
    const fill = window.getComputedStyle(row.querySelector('.jev-fill'));
    const track = window.getComputedStyle(row.querySelector('.jev-track'));
    return {value: row.querySelector('.jev-val').textContent, width: fill.width,
      color: fill.backgroundColor, background: track.backgroundColor, warning: row.querySelector('.conf-tip')?.textContent};
  });
}

test('评分条保留小数比例，分歧提示只跟随对应维度，未评分保持空白', t => {
  const rows = scoreRows(t, papers[0]);
  assert.deepEqual(rows.map(row => row.width), ['68.7%', '51.4%', '24.2%', '0%']);
  assert.deepEqual(rows.map(row => row.value), ['6.87', '5.14', '2.42', '未评分 (证据不足)']);
  assert.deepEqual(rows.map(row => row.warning), [undefined, undefined, '⚠️ 分歧度高', undefined]);
});

test('四个评分维度均在轨道上显示各自的填充颜色', t => {
  const rows = scoreRows(t, papers[1]);
  for (const row of rows) {
    assert.ok(row.color && !['rgba(0, 0, 0, 0)', 'transparent', row.background].includes(row.color), row.color);
  }
  assert.equal(new Set(rows.map(row => row.color)).size, 4);
  assert.deepEqual(rows.map(row => row.width), ['64.2%', '27.7%', '73.3%', '22.6%']);
});
