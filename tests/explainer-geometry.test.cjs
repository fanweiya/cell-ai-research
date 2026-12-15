const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');

let browser, page, inspectDiagrams;
before(async () => {
  ({ inspectDiagrams } = await import('../tools/explainer_geometry.mjs'));
  browser = await chromium.launch();
  page = await browser.newPage();
});
after(async () => { await browser?.close(); });

test('按论文、图号与原路径修复反馈终点，其余图仍能检出悬空', async () => {
  const { artwork, fitDiagrams } = await import('../tools/explainer_fit.mjs');
  const drawing = `<div class="frame"><svg class="ve-svg" viewBox="0 0 960 400">
    <path class="ve-e" d="M840 226V300H360V252"/>
    <g class="ve-n" transform="translate(275 132)"><rect class="sh" width="170" height="96" rx="8"/><text class="ve-kind" x="85" y="24">同向纠正</text><text x="85" y="48">按方向分组</text><text class="sub" x="85" y="72">跨图像聚合</text></g>
    <g class="ve-n is-key" transform="translate(755 132)"><rect class="sh" width="170" height="96" rx="8"/><text class="ve-kind" x="85" y="24">参考对照</text><text x="85" y="48">比较并更新</text><text class="sub" x="85" y="72">旧类 πt−1、新类 πSFT</text></g>
  </svg></div>`;
  const inspect = () => page.evaluate(inspectDiagrams, { checkLinks: true });
  await page.setContent(drawing);
  await page.evaluate(fitDiagrams, artwork);
  assert.ok((await inspect()).problems.some(p => p.includes('终点悬空')));
  await page.setContent(`<a href="https://arxiv.org/abs/2611.41308">原文</a>${drawing}`);
  await page.evaluate(fitDiagrams, artwork);
  assert.equal(await page.locator('path.ve-e').getAttribute('d'), 'M840 228V300H360V234');
  assert.deepEqual((await inspect()).problems, []);
});

test('窄屏图内滚动，保留可读字号、文字边距与深色主题编号', async () => {
  const { artwork, fitDiagrams } = await import('../tools/explainer_fit.mjs');
  const { inspectDisplay } = await import('../tools/explainer_geometry.mjs');
  const phone = await browser.newPage({ viewport: { width: 320, height: 820 }, colorScheme: 'dark' });
  try {
    // 2610.32041v1 的首个阶段。
    await phone.setContent(`<style>.stage-n{font-size:12px;fill:var(--fq);font-variant-numeric:tabular-nums}</style>
      <div class="frame"><svg class="ve-svg" viewBox="0 0 960 500">
        <g class="ve-n" transform="translate(105,110)"><rect class="sh" width="180" height="96" rx="8"/>
        <text class="ve-kind" x="90" y="24">读入</text><text x="90" y="52">读入频谱</text>
        <text class="sub" x="90" y="74">二维 FFT，复数值</text>
        <circle class="stage-badge" cx="0" cy="0" r="15"/><text class="stage-n" x="0" y="0">1</text></g>
      </svg></div>`);
    await phone.addStyleTag({ path: require.resolve('../tools/openpaper.css') });
    const issues = await phone.evaluate(inspectDisplay);
    assert.ok(issues.some(p => p.includes('字号')));
    await phone.evaluate(fitDiagrams, artwork);
    assert.deepEqual(await phone.evaluate(inspectDisplay), []);
    const result = await phone.evaluate(() => {
      const frame = document.querySelector('.frame');
      frame.scrollLeft = frame.scrollWidth;
      const text = document.querySelector('.stage-n');
      const rect = document.querySelector('.sh').getBoundingClientRect();
      const box = document.querySelector('.sub').getBoundingClientRect();
      return {
        overflow: document.documentElement.scrollWidth - innerWidth,
        scroll: frame.scrollLeft,
        size: parseFloat(getComputedStyle(text).fontSize) * text.getScreenCTM().d,
        gap: Math.min(box.left - rect.left, rect.right - box.right, rect.bottom - box.bottom),
        fill: getComputedStyle(text).fill,
      };
    });
    assert.equal(result.overflow, 0);
    assert.ok(result.scroll > 0);
    assert.ok(result.size >= 12);
    assert.ok(result.gap > 3);
    assert.notEqual(result.fill, 'rgb(0, 0, 0)');
  } finally {
    await phone.close();
  }
});

// 2612.14557v1 中两张图的分组、节点与连线，保留原始坐标。
test('检查全部图的分组边界和悬空连线', async () => {
  await page.setContent(`<main>
    <svg class="ve-svg" viewBox="0 0 960 560">
      <rect class="ve-bnd" x="470" y="300" width="400" height="180"/>
      <path class="ve-e" d="M320 338H250"/><path class="ve-e is-async" d="M150 386V470H590"/>
      <g class="ve-n" transform="translate(320 290)"><rect class="sh" width="160" height="96"/></g>
      <g class="ve-n is-key" transform="translate(600 422)"><rect class="sh" width="240" height="96"/></g>
    </svg>
    <svg class="ve-svg" viewBox="0 0 960 360">
      <rect class="ve-bnd" x="40" y="60" width="400" height="250"/>
      <rect class="ve-bnd" x="520" y="60" width="400" height="250"/>
      <g class="ve-n" transform="translate(330 155)"><rect class="sh" width="140" height="70"/></g>
      <g class="ve-n is-new" transform="translate(800 155)"><rect class="sh" width="140" height="70"/></g>
    </svg></main>`);
  const { problems, diagrams } = await page.evaluate(inspectDiagrams, { checkLinks: true });
  assert.equal(diagrams, 2);
  assert.equal(problems.filter(p => p.includes('穿过分组')).length, 4);
  assert.equal(problems.filter(p => p.includes('悬空')).length, 2);
  assert.ok(problems.some(p => p.includes('Fig. 2') && p.includes('30')));
});

test('同一分组内的节点与反馈箭头在不同屏宽下均通过', async () => {
  await page.setContent(`<main><svg class="ve-svg" style="width:100%" viewBox="0 0 960 460" data-return-to="2">
    <rect class="ve-bnd" x="310" y="236" width="320" height="196"/>
    <path class="ve-e" d="M245 113H355"/><path class="ve-e is-hot" d="M575 113H695"/>
    <path class="ve-e" d="M795 161V292"/><path class="ve-e" d="M715 350H600"/>
    <path class="ve-e is-async" d="M500 302V171"/>
    <g class="ve-n" transform="translate(55 65)"><rect class="sh" width="190" height="96"/></g>
    <g class="ve-n" transform="translate(365 65)"><rect class="sh" width="210" height="96"/></g>
    <g class="ve-n" transform="translate(705 65)"><rect class="sh" width="180" height="96"/></g>
    <g class="ve-n" transform="translate(715 302)"><rect class="sh" width="160" height="96"/></g>
    <g class="ve-n is-key" transform="translate(350 302)"><rect class="sh" width="240" height="96"/></g>
  </svg></main>`);
  for (const width of [320, 390, 1080, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    const result = await page.evaluate(inspectDiagrams, { checkLinks: true });
    assert.equal(result.nodes, 5);
    assert.deepEqual(result.problems, []);
  }
  await page.locator('path.ve-e.is-async').evaluate(edge => edge.remove());
  const disconnected = await page.evaluate(inspectDiagrams);
  assert.deepEqual(disconnected.problems, ['Fig. 1 缺少从末节点返回节点 2 的连线']);
});

test('编号圆圈的边缘必须在画布内，支持负坐标的 viewBox', async () => {
  await page.setContent(`<svg viewBox="0 0 980 300">
    <g class="ve-n" transform="translate(10 100)"><rect class="sh" width="160" height="96"/></g>
    <g class="stage-badge" transform="translate(10 100)"><circle r="14"/><text>1</text></g>
  </svg>`);
  const initial = await page.evaluate(inspectDiagrams);
  assert.deepEqual(initial.problems, ['Fig. 1 编号 1 超出画布 4.0 个单位']);
  await page.locator('svg').evaluate(svg => svg.setAttribute('viewBox', '-20 0 1020 300'));
  const corrected = await page.evaluate(inspectDiagrams);
  assert.deepEqual(corrected.problems, []);
});

test('识别重复节点、画布越界和零尺寸框', async () => {
  await page.setContent(`<main><svg class="ve-svg" viewBox="0 0 960 360">
    <g class="ve-n" transform="translate(60 165)"><rect class="sh" width="110" height="70"/></g>
    <g class="ve-n" transform="translate(60 165)"><rect class="sh" width="110" height="70"/></g>
    <g class="ve-n" transform="translate(890 145)"><rect class="sh" width="100" height="70"/></g>
    <g class="ve-n" transform="translate(425 132)"><rect class="sh" width="0" height="0"/></g>
  </svg></main>`);
  const { problems } = await page.evaluate(inspectDiagrams);
  for (const what of ['重叠', '超出画布', '尺寸']) assert.ok(problems.some(p => p.includes(what)));
});
