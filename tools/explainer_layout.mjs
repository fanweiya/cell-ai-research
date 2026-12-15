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
body, main, article, section, figure, .wrap, .frame { min-width: 0; overflow-wrap: anywhere; }
nav.ve-toc, .frame, div.ve-svg, :is(figure,div):has(> svg[viewBox]:not([aria-hidden])) {
  min-width: 0; max-width: 100%; box-sizing: border-box; overflow-x: auto;
}
@media (max-width: 560px) {
  .fig-pair { grid-template-columns: minmax(0, 1fr) !important; }
  pre, table { max-width: 100%; overflow-x: auto; }
  table { display: block; }
}
svg.ve-svg text.ve-label { fill: var(--text-dim); font-size: 14px; }
div.ve-svg, div.ve-svg > svg { background: var(--bg); }
svg.ve-svg .ve-n circle.stage-badge { fill: var(--text); }
svg.ve-svg .ve-n text.stage-n { fill: var(--bg); }
svg.ve-svg .ve-n text[text-anchor="start"] { text-anchor: start; }
svg.ve-svg .ve-n text[text-anchor="end"] { text-anchor: end; }
</style>\n` });
  return serialize(doc);
}
