import { addClass, find, hasClass, parseHtml, serialize } from './visual-explainer/plugins/visual-explainer/kit/html.mjs';

// 让结构图使用 kit 按 viewBox 计算的最小宽度，滚动范围限制在图内。
export function prepareDiagrams(source) {
  const doc = parseHtml(source);
  const [head] = find(doc, n => n.name === 'head');
  if (!head) throw new Error('图解缺少 head');
  for (const svg of find(doc, n => n.name === 'svg')) {
    if (!hasClass(svg, 've-svg') && find(svg, n => hasClass(n, 've-n')).length) addClass(svg, 've-svg');
  }
  head.children.push({ html: `<style data-explainer-layout>
figure:has(> svg.ve-svg) { max-width: 100%; overflow-x: auto; }
svg.ve-svg text.ve-label { fill: var(--text-dim); font-size: 14px; }
svg.ve-svg .ve-n text[text-anchor="start"] { text-anchor: start; }
svg.ve-svg .ve-n text[text-anchor="end"] { text-anchor: end; }
</style>\n` });
  return serialize(doc);
}
