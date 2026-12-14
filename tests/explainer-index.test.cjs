const {test} = require('node:test');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

// 摘取三篇图解的日期栏和标题，保留原文中分隔符两侧的空格。
const articles = [
  ['2612.17965v1', '2026-12-11', '检测/追踪', 'AuraID 2.0 把图像判读与仪器控制接进同一轮采集'],
  ['2612.16492v1', '2026-12-10', '分割/追踪', '合成视频加时间修正让电镜纳米颗粒分割更稳定'],
  ['2612.14557v1', '2026-12-09', '分割 / 组织病理', '视觉语言模型反复修正一整份实例集合，细胞核分割在三个基准上成为最准的语言驱动方法'],
];

function buildDirectory(t) {
  const root = path.resolve(__dirname, '..');
  const tmp = path.join(root, 'tmp');
  mkdirSync(tmp, {recursive: true});
  const dir = mkdtempSync(path.join(tmp, 'explainer-index-'));
  t.after(() => rmSync(dir, {recursive: true}));
  const papers = articles.map(([arxiv_id, published_date, topics, title]) => {
    writeFileSync(path.join(dir, `${arxiv_id}.html`),
      `<p class="eyebrow">图解 · ${topics} · ${published_date}</p><h1>${title}</h1>`);
    return {arxiv_id, published_date};
  });
  execFileSync(process.env.PYTHON || 'python3', ['-c', `
import json, sys
from pathlib import Path
from tools import build_explainer_index as directory
directory.EXPLAINERS = Path(sys.argv[1])
directory.OUT = directory.EXPLAINERS / 'index.html'
directory.build(json.load(sys.stdin))
`, dir], {cwd: root, input: JSON.stringify(papers), env: {...process.env, PYTHONPATH: ''}});
  return readFileSync(path.join(dir, 'index.html'), 'utf8');
}

test('图解目录按主题和关键词筛选后，实际显示的卡片与计数一致', async t => {
  const html = buildDirectory(t);
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.setContent(html);
  const check = async (...indices) => {
    const links = await page.locator('a.card:visible').evaluateAll(cards => cards.map(c => c.getAttribute('href')));
    assert.deepEqual(links, indices.map(i => `${articles[i][0]}.html`));
    assert.equal(await page.locator('#shown').textContent(), String(indices.length));
    assert.equal(await page.locator('#empty').isVisible(), indices.length === 0);
  };
  const search = page.getByRole('searchbox');
  await check(0, 1, 2);
  await page.getByRole('button', {name: '追踪 (2)'}).click();
  await check(0, 1);
  await search.fill('auraid');
  await check(0);
  await search.fill('2026-12-09');
  await check();
  await page.getByRole('button', {name: '全部'}).click();
  await check(2);
  await search.fill('');
  await check(0, 1, 2);
  const segmentation = page.getByRole('button', {name: /分割/});
  assert.equal(await segmentation.count(), 1);
  assert.equal(await segmentation.textContent(), '分割 (2)');
  await segmentation.click();
  await check(1, 2);
});
