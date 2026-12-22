const test = require('node:test');
const assert = require('node:assert/strict');
const { JSDOM } = require('jsdom');

// arXiv:2612.20167v1 §2.1、§2 和 2609.36406v1 §2.5 的公式。
test('OpenPaper 区分独立和行内公式，保留可核对的原始表达式', async () => {
  const { renderFormula } = await import('../tools/explainer_math.mjs');
  const equations = [
    String.raw`\min_{c}\;\bigl\lVert y - G(y)c - y^{0}\bigr\rVert_{2}^{2}`,
    String.raw`\nabla\mathcal{M}_{\sigma}(y)=\sum_{k}W_{k}^{\mathsf T}\nabla\beta\bigl(W_{k}y\bigr)c_{k}=G(y)c`,
    String.raw`\mathcal{H}_{q}^{(t)}`,
  ];
  const source = `<pre>${renderFormula('pre', equations[0])}</pre><pre>${renderFormula('pre', equations[1])}</pre><p>式中 ${renderFormula('span', equations[2])} 是当前候选记忆</p>`;
  const doc = new JSDOM(source).window.document;
  assert.deepEqual([...doc.querySelectorAll('math annotation')].map(node => node.textContent), equations);
  assert.equal(doc.querySelectorAll('pre > .katex math[display="block"]').length, 2);
  assert.equal(doc.querySelectorAll('p math:not([display="block"])').length, 1);
  assert.ok(doc.querySelector('pre math msubsup'));
  assert.ok(doc.querySelector('pre + pre math munderover, pre + pre math munder'));
});
