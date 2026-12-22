import katex from '../vendor/katex/katex.min.js';

export function renderFormula(tag, tex) {
  if (tag !== 'pre' && tag !== 'span') throw new Error('✗ 公式需要 pre 或 span');
  if (!tex.trim()) throw new Error('✗ 公式为空');
  return katex.renderToString(tex.trim(), {
    displayMode: tag === 'pre', output: 'mathml', trust: false, throwOnError: true, maxExpand: 500, maxSize: 12,
  });
}
