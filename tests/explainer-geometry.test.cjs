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
