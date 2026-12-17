import { readdir } from 'node:fs/promises';
import { basename, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';

// 在浏览器内测量。所有包围框均转换到各自 SVG 的 viewBox 坐标系。
export function inspectDiagrams({ checkLinks = false } = {}) {
  const report = { diagrams: 0, nodes: 0, panels: 0, problems: [] };
  const eps = 0.001;
  const exceeds = (a, b) => Math.max(b.l - a.l, b.t - a.t, a.r - b.r, a.b - b.b);
  const overlaps = (a, b) => Math.min(a.r, b.r) - Math.max(a.l, b.l) > eps &&
    Math.min(a.b, b.b) - Math.max(a.t, b.t) > eps;
  const distance = (p, b) => Math.hypot(Math.max(0, b.l - p.x, p.x - b.r), Math.max(0, b.t - p.y, p.y - b.b));
  const figures = [...document.querySelectorAll('figure')];
  for (const [index, svg] of [...document.querySelectorAll('svg')].entries()) {
    const elements = selector => [...svg.querySelectorAll(selector)].filter(e => e.ownerSVGElement === svg);
    const groups = elements('g.ve-n');
    const borders = elements('rect.ve-bnd, g.ve-bnd > rect');
    if (!groups.length && !borders.length) continue;
    const number = figures.indexOf(svg.closest('figure')) + 1 || index + 1;
    const fail = issue => report.problems.push(`Fig. ${number} ${issue}`);
    report.diagrams++;
    report.nodes += groups.length;
    report.panels += borders.length;
    const vb = svg.viewBox.baseVal;
    const canvas = { l: vb.x, t: vb.y, r: vb.x + vb.width, b: vb.y + vb.height };
    const inverse = svg.getScreenCTM()?.inverse();
    if (!vb.width || !vb.height || !Number.isFinite(inverse?.a)) {
      fail('画布无法测量，请检查 viewBox 与显示尺寸');
      continue;
    }
    const matrix = el => inverse.multiply(el.getScreenCTM());
    function bounds(el) {
      const { x, y, width, height } = el.getBBox();
      const transform = matrix(el);
      const points = [x, x + width].flatMap(u => [y, y + height].map(v => new DOMPoint(u, v).matrixTransform(transform)));
      const xs = points.map(p => p.x), ys = points.map(p => p.y);
      return { l: Math.min(...xs), t: Math.min(...ys), r: Math.max(...xs), b: Math.max(...ys) };
    }
    function checkBox(box, name) {
      if (!(box.r - box.l > eps && box.b - box.t > eps)) fail(`${name} 尺寸无效`);
      if (exceeds(box, canvas) > eps) fail(`${name} 超出画布 ${exceeds(box, canvas).toFixed(1)} 个单位`);
    }
    const panels = borders.map(bounds);
    panels.forEach((box, i) => {
      checkBox(box, `分组 ${i + 1}`);
      for (let j = 0; j < i; j++) {
        const other = panels[j];
        if (overlaps(box, other) && exceeds(box, other) > eps && exceeds(other, box) > eps) {
          fail(`分组 ${i + 1} 与分组 ${j + 1} 交叉`);
        }
      }
    });
    function checkPanels(box, name) {
      panels.forEach((panel, j) => {
        const overflow = exceeds(box, panel);
        if (overlaps(box, panel) && overflow > eps) fail(`${name} 穿过分组 ${j + 1} 边界，超出 ${overflow.toFixed(1)} 个单位`);
      });
    }
    elements('.stage-badge circle').forEach((badge, i) => {
      const box = bounds(badge), name = `编号 ${i + 1}`;
      checkBox(box, name);
      checkPanels(box, name);
    });
    const nodes = groups.map(g => {
      const box = bounds(g.querySelector('.sh') ?? g.querySelector('rect') ?? g);
      // 数据库图标的顶盖与柱身属于同一节点。
      const lid = g.querySelector('ellipse.sh.lid');
      if (!lid) return box;
      const cap = bounds(lid);
      return { l: Math.min(box.l, cap.l), r: Math.max(box.r, cap.r),
        t: Math.min(box.t, cap.t), b: Math.max(box.b, cap.b) };
    });
    const comparison = svg.closest('#design, #tradeoff') && panels.length === 2;
    nodes.forEach((box, i) => {
      const name = `节点 ${i + 1}`;
      checkBox(box, name);
      for (let j = 0; j < i; j++) {
        if (overlaps(nodes[j], box)) fail(`${name} 与节点 ${j + 1} 重叠`);
      }
      checkPanels(box, name);
      if (comparison && !panels.some(panel => overlaps(box, panel))) fail(`${name} 在两个对比分组之外`);
    });
    // 新流程图可注明反馈目标，独立注释与分支端点按实际图元定位。
    const feedback = svg.getAttribute('data-return-to');
    if (!checkLinks && feedback === null) continue;
    const edges = elements('path.ve-e, line.ve-e, polyline.ve-e');
    const anchors = elements('text:not(.ve-el, .ve-bnd-t), .ve-port').filter(e => !e.closest('.ve-n, .stage-badge')).map(bounds);
    const connections = edges.map((edge, i) => {
      const length = edge.getTotalLength();
      if (!length) {
        fail(`连线 ${i + 1} 长度为零`);
        return [0, 0];
      }
      return [0, length].map((position, end) => {
        const point = edge.getPointAtLength(position).matrixTransform(matrix(edge));
        const node = nodes.findIndex(box => distance(point, box) <= 12);
        if (node === -1 && !anchors.some(box => distance(point, box) <= 12) &&
            !edges.some(other => other !== edge && other.isPointInStroke(point.matrixTransform(matrix(other).inverse())))) {
          fail(`连线 ${i + 1} ${end ? '终点' : '起点'}悬空 (${Math.round(point.x)},${Math.round(point.y)})`);
        }
        return node + 1;
      });
    });
    if (feedback !== null) {
      const target = Number(feedback);
      if (!Number.isInteger(target) || target < 1 || target >= nodes.length ||
          !connections.some(([from, to]) => from === nodes.length && to === target)) {
        fail(`缺少从末节点返回节点 ${feedback} 的连线`);
      }
    }
  }
  if (!report.nodes) report.problems.push('页面缺少机制图节点');
  return report;
}

// 用最终页面的屏幕坐标检查字号，允许宽图在自己的容器内滚动。
export function inspectDisplay() {
  const problems = [];
  if (document.documentElement.scrollWidth > innerWidth) problems.push('页面横向溢出');
  const dark = matchMedia('(prefers-color-scheme: dark)').matches;
  for (const svg of document.querySelectorAll('svg[viewBox]')) {
    const labels = svg.querySelectorAll('text');
    if (!labels.length) continue;
    const rect = svg.getBoundingClientRect();
    if (rect.right > innerWidth + 1 || rect.left < -1) {
      let parent = svg.parentElement;
      while (parent && !(['auto', 'scroll'].includes(getComputedStyle(parent).overflowX) &&
        parent.scrollWidth >= rect.width - 1)) parent = parent.parentElement;
      if (!parent) problems.push('图形超宽且无法在图内滚动');
    }
    for (const label of labels) {
      const name = label.textContent.trim();
      if (!name) continue;
      const style = getComputedStyle(label), m = label.getScreenCTM();
      const size = parseFloat(style.fontSize) * Math.hypot(m.c, m.d);
      if (!(size >= 12)) problems.push(`图中文字「${name}」字号 ${size.toFixed(2)}px`);
      if (dark && ['rgb(0, 0, 0)', 'none'].includes(style.fill)) problems.push(`深色模式文字「${name}」缺少可读颜色`);
    }
  }
  return problems;
}

export async function auditPages(files, { checkLinks = false, prepare } = {}) {
  if (!files.length) throw new Error('没有可检查的图解页面');
  const browser = await chromium.launch();
  const queue = files.slice();
  const results = [];
  try {
    await Promise.all(Array.from({ length: Math.min(files.length, 8) }, async () => {
      const page = await browser.newPage({ reducedMotion: 'reduce', javaScriptEnabled: false });
      await page.route('**/*', route => route.request().resourceType() === 'document' ? route.continue() : route.abort());
      while (queue.length) {
        const file = queue.shift();
        await page.goto(pathToFileURL(resolve(file)).href);
        if (prepare) {
          await prepare(page, file);
          await page.reload();
        }
        const problems = [];
        let result;
        for (const width of [320, 375, 390, 1280]) {
          await page.setViewportSize({ width, height: 820 });
          for (const colorScheme of ['light', 'dark']) {
            await page.emulateMedia({ colorScheme });
            result = await page.evaluate(inspectDiagrams, { checkLinks });
            const display = await page.evaluate(inspectDisplay);
            for (const issue of [...result.problems, ...display]) problems.push(`${width}px ${colorScheme} ${issue}`);
          }
        }
        results.push({ file, ...result, problems });
      }
    }));
  } finally {
    await browser.close();
  }
  return results.sort((a, b) => a.file.localeCompare(b.file));
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  const dir = process.argv[2];
  const files = (await readdir(dir)).filter(f => /^(?:\d.*|doi-[\da-f]{24})\.html$/.test(f)).map(f => resolve(dir, f));
  const results = await auditPages(files, { checkLinks: true });
  const count = field => results.reduce((n, r) => n + r[field], 0);
  const failures = results.filter(r => r.problems.length);
  for (const { file, problems } of failures) for (const issue of problems) console.error(`✗ ${basename(file)} ${issue}`);
  console.log(`检查 ${results.length} 篇，${count('diagrams')} 张结构图，${count('nodes')} 个节点，${count('panels')} 个分组，异常 ${failures.length} 篇`);
  if (!count('diagrams') || failures.length) process.exitCode = 1;
}
