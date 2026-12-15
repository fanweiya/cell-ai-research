import { readFile, writeFile } from 'node:fs/promises';
import { routes } from './explainer_routes.mjs';

// 历史图的输入输出、图例和散点由原图指定。只有原路径吻合时才添加端口。
const inputs = {
  '2511.05782': 'M18 158H60', '2605.26904v1': 'M20 128H180', '2607.25967': 'M130 52V90',
  '2608.13690': 'M20 138H80', '2608.14759': 'M105 176V192', '2608.22281': 'M36 110H120',
  '2610.04853v1': 'M10 92H52', '2610.24023v1': 'M20 248H84', '2610.39151v1': 'M0 110H60',
  '2611.02204v1': 'M40 135H110', '2611.10093v1': 'M14 158H52', '2611.10853v1': 'M6 148H60',
  '2611.18729': 'M20 185H100', '2611.39690': 'M10 110H70', '2612.03664v1': 'M10 125H60',
  '2612.13210v1': 'M10 176H60',
};
const outputs = {
  '2508.14537:1': ['M380 378H290'], '2611.26316v1:1': ['M600 300H540'],
  '2612.06273v1:1': ['M1086 240H1126'], '2612.10922v1:2': ['M875 150H900', 'M875 255H900'],
};
const targets = {
  '2605.08566v1:2': 'rect.ve-slot', '2608.14705:2': 'rect.ve-slot', '2609.18399v1:1': 'rect.ve-slot',
  '2612.14050v2:2': 'rect.ve-slot', '2612.15465v1:1': 'rect.ve-slot', '2612.18876v1:2': 'rect.ve-slot',
  '2608.29253v1:2': 'rect.sh', '2609.03689v1:2': 'rect.sh', '2610.23099v1:1': 'rect.sh',
  '2608.12658:2': 'rect:not(.ve-bnd)', '2608.18166:2': 'rect:not(.ve-bnd),circle[r="4"]',
  '2608.18305:2': 'rect.ve-bnd[x="535"]', '2608.19965:1': 'circle[cx="24"]',
  '2607.25497v1:2': 'circle', '2609.21887v1:1': 'ellipse.sh.lid', '2610.27656v1:2': 'rect.on',
  '2612.06273v1:2': 'path[d^="M390 320"],path[d^="M990 320"]',
};
const captions = {
  '2504.01547:2': ['伪标签', '没有图像约束'], '2606.11846v1:1': ['H&E 全片'], '2607.13116:1': ['AP50'],
  '2608.14355:2': ['私有变异没有单独的出口'], '2608.15537:1': ['掩膜'], '2611.25651v1:2': ['文本','公式','谱图','显微图'],
};
const positions = {
  '2503.05916:2': { '采样': [167], '✕': [167] },
  '2602.05527:1': { '训练分类头': [740,312] },
  '2609.30682v1:2': { '✕': [418,133], 'OOM': [398,106] },
  '2610.28007v1:1': { '阶段 2 · 学聚合 · 40 轮': [335] },
  '2611.32325v1:1': { '继承': [790,360], '复用': [550,531], '再测': [550,386], '发新任务': [811,455], '修正': [696,120] },
  '2611.33792v1:1': { '打分': [510,133], '编码': [726,50] },
  '2612.01001v1:1': { '打分': [390,376], '拼接': [971,201] },
  '2612.05599v1:1': { '重标': [600,236], '照标回答': [702,340], '写请求': [360,288], '返回图块': [360,337], '先走一遍': [404,144] },
  '2612.13047v1:1': { '打分': [330,280], '重建': [546,217] },
  '2612.13360:1': { '打分': [330,280], '拼接': [160,355] },
};
const illustrations = {
  '2605.31426:2': ['M86 150Q176 120 246 158T416 246', 'M554 140Q620 190 688 246Q760 190 884 142'],
  '2608.09636:2': ['M100 250H150M175 250H225M250 250H300M325 250H375'],
  '2608.18166:2': ['M700 172H710M764 157H774'],
  '2610.23099v1:2': ['M285 120V300', 'M560 205H890'],
};
// 为纵向箭头的文字预留行间距。坐标均为源图单位，标签随对应的行移动。
const spacing = {
  '2603.16160v1:2': { rows: {180:10, 260:20}, labels: {172:[24,6], 252:[24,16], 345:[0,20], 368:[0,20]}, panel:350 },
  '2604.12318v1:2': { rows: {292:16}, labels: {286:[24,10]} },
  '2607.22505:2': { rows: {190:16}, column:530, labels: {182:[21,11]} },
  '2608.00405v1:2': { rows: {140:16, 200:32, 260:48}, labels: {136:[22,9], 196:[22,25], 256:[22,41]}, panel:320 },
  '2609.00846:2': { rows: {160:10, 240:20}, labels: {154:[0,5], 234:[0,15], 322:[0,20]}, panel:300 },
  '2609.01310:2': { rows: {210:10, 290:20, 370:30}, labels: {198:[29,10], 278:[29,20], 358:[29,30]} },
  '2612.13244:2': { rows: {240:30}, labels: {235:[0,15], 207:[10,0], 297:[10,30]}, panel:318 },
};
export const artwork = { routes, inputs, outputs, targets, captions, positions, illustrations, spacing };

// 在禁用页面脚本的 Chromium 中排版，输出静态 SVG。页面加载时无需重新计算。
export function fitDiagrams(spec) {
  const paper = [...document.querySelectorAll('a[href^="https://arxiv.org/"]')]
    .find(a => !a.hash && /^\/(abs|html|pdf)\/\d{4}\.\d{4,5}(v\d+)?$/.test(a.pathname));
  const pid = paper?.pathname.split('/').at(-1);
  const figures = [...document.querySelectorAll('figure')];
  const drawings = [...document.querySelectorAll('svg')].filter(s => s.querySelector('text'));
  const set = (el, attrs) => {
    for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, value);
  };
  const overlap = (a, b, gap) => a.l < b.r + gap && b.l < a.r + gap && a.t < b.b + gap && b.t < a.b + gap;
  const inside = (a, b, gap) => a.l >= b.l + gap && a.r <= b.r - gap && a.t >= b.t + gap && a.b <= b.b - gap;
  const center = b => [(b.l + b.r) / 2, (b.t + b.b) / 2];
  const shift = (b, x, y) => ({ l: b.l + x, t: b.t + y, r: b.r + x, b: b.b + y });
  return drawings.map((svg, i) => {
    const number = figures.indexOf(svg.closest('figure')) + 1 || i + 1;
    const key = `${pid}:${number}`;
    const all = selector => [...svg.querySelectorAll(selector)].filter(e => e.ownerSVGElement === svg);
    const vb = svg.viewBox.baseVal;
    // 编号对应正文步骤。同一阶段的多个模型共用一个编号。
    if (key === '2607.04740v1:1') {
      const steps = all('g > circle + text');
      if (steps.map(t => t.textContent).join(',') === '1,2,4,5,6') {
        steps.forEach((t, index) => { t.textContent = String(index + 1); });
      }
    }
    if (key === '2612.01001v1:1') {
      const steps = all('g.stage-badge > text');
      const first = svg.querySelector('g.ve-n[transform="translate(20 100)"]');
      if (first && steps.map(t => t.textContent).join(',') === '2,3,4,5') {
        const badge = steps[1].parentElement.cloneNode(true);
        badge.setAttribute('transform', 'translate(20 84)');
        badge.querySelector('text').textContent = '1';
        first.after(badge);
      }
    }
    const texts = all('text');
    const matrix = el => svg.getScreenCTM().inverse().multiply(el.getScreenCTM());
    function box(el) {
      const { x, y, width, height } = el.getBBox(), m = matrix(el);
      const pts = [x, x + width].flatMap(u => [y, y + height].map(v => new DOMPoint(u, v).matrixTransform(m)));
      const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
      return { l: Math.min(...xs), r: Math.max(...xs), t: Math.min(...ys), b: Math.max(...ys) };
    }
    function translate(el, dx, dy) {
      if (Math.abs(dx) + Math.abs(dy) < 0.01) return;
      const inverse = matrix(el.parentElement).inverse();
      const delta = new DOMPoint(dx, dy, 0, 0).matrixTransform(inverse);
      const move = `translate(${delta.x.toFixed(2)} ${delta.y.toFixed(2)})`;
      el.setAttribute('transform', `${move} ${el.getAttribute('transform') ?? ''}`.trim());
    }
    function terminal(edge, input) {
      const length = edge.getTotalLength();
      const { x, y } = edge.getPointAtLength(input ? 0 : length).matrixTransform(matrix(edge));
      const mark = document.createElementNS(svg.namespaceURI, input ? 'circle' : 'rect');
      set(mark, input ? { cx: x, cy: y, r: 5 } : { x: x - 5, y: y - 5, width: 10, height: 10, rx: 2 });
      set(mark, { class: 've-port', fill: 'var(--text)', stroke: 'var(--bg)', 'stroke-width': 1 });
      const title = document.createElementNS(svg.namespaceURI, 'title');
      title.textContent = input ? '输入' : '输出';
      mark.append(title);
      svg.append(mark);
    }
    let rerouted = false;
    for (const edge of all('path.ve-e')) {
      const d = edge.getAttribute('d');
      const next = spec.routes[key]?.[d];
      if (next) {
        if (Array.isArray(next)) {
          const branch = edge.cloneNode(false);
          branch.removeAttribute('id');
          set(edge, { d: next[0] });
          set(branch, { d: next[1] });
          edge.after(branch);
        } else set(edge, { d: next });
        rerouted = true;
      }
      if (number === 1 && spec.inputs[pid] === d) terminal(edge, true);
      if (spec.outputs[key]?.includes(d)) terminal(edge, false);
      // 曲线图、断续示意线与阈值线使用独立图形样式。
      if (spec.illustrations[key]?.includes(d)) {
        edge.classList.replace('ve-e', 'chart-line');
        set(edge, { fill: 'none', stroke: edge.classList.contains('hot') ? 'var(--accent)' : 'var(--text-dim)', 'stroke-width': 2 });
        if (key === '2610.23099v1:2') edge.setAttribute('stroke-dasharray', '6 4');
        if (key !== '2608.18166:2') edge.removeAttribute('marker-end');
      }
    }
    const layout = rerouted && spec.spacing[key];
    if (layout) {
      for (const group of all('g.ve-n')) {
        const rect = box(group.querySelector('.sh'));
        const left = Math.round(rect.l);
        if (layout.column !== undefined && left !== layout.column) continue;
        const dx = key === '2612.13244:2' && left === 220 ? 20 : 0;
        translate(group, dx, layout.rows[Math.round(rect.t)] ?? 0);
      }
      for (const el of all('text.ve-el, text.ve-tag, text.ve-x')) {
        const delta = layout.labels[el.getAttribute('y')];
        if (delta) translate(el, ...delta);
      }
      if (layout.panel) for (const panel of all('rect.ve-bnd')) set(panel, { height: layout.panel });
      if (key === '2612.13244:2') vb.height = 370;
      if (key === '2609.01310:2') for (const rect of all('rect.sh[height="136"]')) set(rect, { height: 146 });
    }
    if (key === '2608.05844:2') {
      for (const rect of all('rect.ve-bnd[height="320"]')) rect.setAttribute('height', '350');
      for (const text of all('.ve-tag[y="346"]')) text.setAttribute('y','378');
    }
    if (key === '2612.12003v1:2' && rerouted) {
      for (const rect of all('.ve-n rect.sh[width="30"]')) set(rect, { x: -20, width: 50 });
    }
    if (key === '2612.12627v1:1') {
      for (const rect of all('.ve-n rect.sh[width="40"]')) rect.setAttribute('width','48');
    }
    if (key === '2608.15915:1') {
      const body = svg.querySelector('path.sh[d="M0 14v58a70 12 0 0 0 140 0V14"]');
      if (body) body.setAttribute('d', 'M0 14v72a70 12 0 0 0 140 0V14');
    }
    if (key === '2609.21887v1:1') {
      const body = svg.querySelector('path.sh[d="M490 224v50a70 11 0 0 0 140 0v-50z"]');
      if (body) {
        body.setAttribute('d', 'M470 224v60a90 11 0 0 0 180 0v-60z');
        svg.querySelector('ellipse.lid[cx="560"]').setAttribute('rx', '90');
      }
    }
    if (spec.targets[key]) for (const el of all(spec.targets[key])) {
      if (el.closest('defs,.ve-n,.stage-badge') || (el.matches('circle') && el.r.baseVal.value > 8)) continue;
      el.classList.add('ve-port');
    }
    const badgeLabels = new Map();
    for (const el of texts) {
      const label = el.textContent.trim();
      const disc = el.parentElement.querySelector(':scope > circle');
      if (disc && (el.matches('.stage-n') || (el.parentElement.children.length === 2 && disc.r.baseVal.value >= 10))) {
        badgeLabels.set(el, disc);
        if (!el.closest('.ve-n') && /^\d+$/.test(label)) el.parentElement.classList.add('stage-badge');
      }
      if (getComputedStyle(el).fill === 'rgb(0, 0, 0)') {
        const badge = el.closest('.stage-badge')?.querySelector('circle');
        if (badge) badge.style.fill = 'var(--text)';
        el.style.setProperty('fill', badge ? 'var(--bg)' : 'var(--text)', 'important');
      }
      if (el.closest('.ve-n,.stage-badge') || badgeLabels.has(el)) continue;
      if (key === '2603.05202:1' && el.matches('.ve-label[x="500"]')) el.setAttribute('text-anchor', 'middle');
      if (key === '2607.25497v1:2' && label === '排位 149 才出现') set(el, {x: 349, y: 131});
      if (key === '2608.03664v1:1' && label === '高分辨率查询网格') el.setAttribute('x', '24');
      if (key === '2610.03693v1:1' && label.startsWith('阶段二 NEO')) set(el, { x: 240, y: 328 });
      if (key === '2610.23099v1:1' && label === '读入') el.setAttribute('y', '112');
      if (key === '2610.25977:2' && el.matches('.ve-el[y="352"]')) set(el, { x: label.startsWith('≥') ? 596 : 864, y: 348 });
      if (key === '2611.02681v1:1' && label === '编码') el.setAttribute('x', '435');
      if (key === '2611.02681v1:1' && label === '前向') el.setAttribute('x', '875');
      if (key === '2611.22152v1:2' && label.startsWith('本文做法（INNReg')) el.setAttribute('x', '692');
      if (key === '2612.14050v2:1' && rerouted) {
        if (label === '读入视觉记忆') set(el, { x: 600, y: 226 });
        if (label === '编码' && el.getAttribute('y') === '270') set(el, { x: 426, y: 226 });
      }
      if (key === '2612.14987v1:2' && rerouted) {
        if (label === '收尾') set(el, { x: 339, y: 402 });
        if (label === '✕') set(el, { x: 185, y: 283 });
        if (label === '打分' && el.getAttribute('x') === '272') set(el, { x: 358, y: 238 });
      }
      if (spec.captions[key]?.some(c => label.startsWith(c)) && (label !== '伪标签' || el.getAttribute('y') === '212')) {
        el.classList.add('ve-port');
      }
      const pos = rerouted && spec.positions[key]?.[label];
      if (pos) {
        el.setAttribute('x', pos[0]);
        if (pos.length === 2) el.setAttribute('y', pos[1]);
      }
    }
    if (svg.matches('.ve-bars')) {
      // 统一移动条形和读数，保留每条柱的长度与比例。
      const names = texts.filter(el => !el.hasAttribute('x'));
      const dx = Math.ceil(Math.max(0, ...names.map(el => box(el).r + 10 - 84)));
      if (dx) for (const el of all('rect[x],text[x]')) if (el.getAttribute('x') >= 84) {
        el.setAttribute('x', Number(el.getAttribute('x')) + dx);
      }
      vb.width = Math.ceil(Math.max(vb.width + dx, ...texts.map(el => box(el).r + 5)));
    }
    // 按最小实际字号计算所需宽度，让窄屏只在图内滚动。
    const font = Math.min(...texts.map(el => parseFloat(getComputedStyle(el).fontSize) * Math.hypot(matrix(el).c, matrix(el).d)));
    if (!(font > 0 && vb.width > 0)) throw new Error(`${key} 无法测量文字`);
    const style = getComputedStyle(svg);
    const inset = style.boxSizing === 'border-box' ? [style.paddingLeft,style.paddingRight,style.borderLeftWidth,style.borderRightWidth].reduce((n,v) => n + parseFloat(v),0) : 0;
    const minWidth = Math.ceil(vb.width * 12.1 / font + inset);
    if (minWidth > parseFloat(getComputedStyle(svg).minWidth) || svg.getBoundingClientRect().width < minWidth) {
      svg.style.setProperty('min-width', `${minWidth}px`);
      svg.style.height = 'auto';
    }
    if (svg.matches('.ve-bars')) return svg.outerHTML;
    const nodes = all('g.ve-n').map(g => ({ g, rect: box(g.querySelector('.sh,rect') ?? g) }));
    const panels = all('rect.ve-bnd,g.ve-bnd > rect').map(box);
    const badges = [...badgeLabels.values()];
    for (const [t,badge] of badgeLabels) {
      const [x,y] = center(box(badge)), [u,v] = center(box(t));
      if (Math.abs(x-u) > 1 || Math.abs(y-v) > 2) translate(t, x-u, y-v);
      // 方角节点的边线经过编号中心，把编号移至节点上方。
      if (['2610.24023v1:1', '2612.06273v1:1', '2612.06730v1:1'].includes(key) &&
          t.parentElement.matches('g.stage-badge') && nodes.some(n => Math.hypot(n.rect.l-x, n.rect.t-y) < 1)) {
        translate(t.parentElement, 0, -16);
      }
    }
    for (const { g, rect } of nodes) {
      if (!g.querySelector('.sh,rect')) continue;
      const lines = [...g.querySelectorAll('text')].filter(t => !t.closest('.stage-badge') && !badgeLabels.has(t));
      const lid = g.querySelector('ellipse.sh.lid');
      if (lid) rect.t = box(lid).b;
      for (const line of lines) {
        const b = box(line);
        const maxWidth = rect.r - rect.l - 14;
        if (b.r - b.l > maxWidth && maxWidth > 0) {
          set(line, { textLength: maxWidth / Math.abs(matrix(line).a), lengthAdjust: 'spacingAndGlyphs' });
        }
        const now = box(line);
        if (now.l < rect.l + 5 || now.r > rect.r - 5) translate(line, center(rect)[0] - center(now)[0], 0);
      }
      const rows = lines.map(el => ({ el, b: box(el) })).sort((a,b) => a.b.t - b.b.t);
      const stack = rows.every(({b}, j) => !j || Math.abs(center(b)[0] - center(rows[j-1].b)[0]) < 15);
      if (stack && rows.some(({b}, j) => b.t < rect.t + 4 || b.b > rect.b - 4 || (j && b.t < rows[j-1].b.b + 1))) {
        const height = rows.reduce((h,{b}) => h + b.b - b.t, 0);
        const gap = Math.min(5, (rect.b - rect.t - height - 10) / Math.max(1, rows.length - 1));
        let top = center(rect)[1] - (height + gap * (rows.length - 1)) / 2;
        for (const {el,b} of rows) {
          translate(el, 0, top - b.t);
          top += b.b - b.t + gap;
        }
      }
    }
    // 独立标注保留其分组，按离原位置的距离搜索空白区域。
    const obstacles = [...nodes.map(n => n.rect), ...badges.map(box)];
    const points = [];
    for (const edge of all('path.ve-e,line.ve-e,polyline.ve-e,path.chart-line,path.ve-axis,circle[stroke]')) {
      const m = matrix(edge), len = edge.getTotalLength();
      for (let t = 0; t <= len; t += 3) points.push(edge.getPointAtLength(t).matrixTransform(m));
    }
    const canvas = { l: vb.x, t: vb.y, r: vb.x + vb.width, b: vb.y + vb.height };
    const labels = new Map(texts.map(t => [t,box(t)]));
    for (const [el, start] of labels) {
      if (el.closest('.stage-badge,.ve-n') || badgeLabels.has(el)) continue;
      const [x,y] = center(start);
      const containers = panels.filter(p => x > p.l && x < p.r && y > p.t && y < p.b);
      const others = panels.filter(p => !containers.includes(p));
      const valid = b => inside(b, canvas, 7) && containers.every(p => inside(b,p,5)) &&
        !others.some(p => overlap(b,p,5)) && !obstacles.some(r => overlap(b,{...r,l:r.l-2,r:r.r+2},3.2)) &&
        ![...labels].some(([t,r]) => t !== el && overlap(b,r,2)) &&
        !points.some(p => p.x >= b.l-6 && p.x <= b.r+6 && p.y >= b.t-5 && p.y <= b.b+5);
      if (valid(start)) continue;
      let best = Infinity, chosen;
      for (let radius = 1; radius <= 120 && radius <= best; radius++) {
        for (let k = -radius; k <= radius; k++) {
          const cost = Math.hypot(k, radius);
          if (cost >= best) continue;
          for (const [dx,dy] of [[k,-radius],[k,radius],[-radius,k],[radius,k]]) {
            const b = shift(start, dx, dy);
            if (!valid(b)) continue;
            best = cost;
            chosen = {b,dx,dy};
            break;
          }
        }
      }
      if (chosen) {
        translate(el, chosen.dx, chosen.dy);
        labels.set(el, chosen.b);
      }
    }
    return svg.outerHTML;
  });
}

export async function fitPage(page, file) {
  const { find, parseHtml, serialize } = await import('./visual-explainer/plugins/visual-explainer/kit/html.mjs');
  await page.setViewportSize({ width: 320, height: 820 });
  await page.emulateMedia({ colorScheme: 'dark' });
  const drawings = await page.evaluate(fitDiagrams, artwork);
  const doc = parseHtml(await readFile(file, 'utf8'));
  const svgs = find(doc, n => n.name === 'svg' && find(n, c => c.name === 'text').length);
  if (svgs.length !== drawings.length) throw new Error('图解中的 SVG 数量不一致');
  svgs.forEach((node, i) => {
    const [updated] = find(parseHtml(drawings[i]), el => el.name === 'svg');
    Object.assign(node, updated);
  });
  await writeFile(file, serialize(doc));
}
