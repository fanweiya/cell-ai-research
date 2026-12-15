const {test} = require('node:test');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

// 摘取三篇图解的日期栏、标题和导语，保留原文中分隔符两侧的空格。
const articles = [
  ['2612.17965v1', '2026-12-11', '检测/追踪', 'AuraID 2.0 把图像判读与仪器控制接进同一轮采集',
    '多模态智能体读入图像与谱图，判断测量质量并找出感兴趣区域，再把结果变成下一次采集动作，由计算机操作代理或仪器接口执行。摘要将这套循环用在四类表征平台上。'],
  ['2612.16492v1', '2026-12-10', '分割/追踪', '合成视频加时间修正让电镜纳米颗粒分割更稳定',
    '只标一帧真实电镜图，让物理模拟补出其余帧的掩膜，再用相邻三帧复查颗粒是否真的出现或消失。模型由此学会分割形状不一的颗粒，并跨帧保住同一颗粒的身份。'],
  ['2612.14557v1', '2026-12-09', '分割 / 组织病理', '视觉语言模型反复修正一整份实例集合，细胞核分割在三个基准上成为最准的语言驱动方法',
    'PathClick 把「用一句话指定要分割什么」写成实例集合的逐步构建与修正。一个视觉语言模型读请求与当前的掩膜轮廓，每步只发一条文本动作，冻结的分割器产出像素。三个细胞核基准上它的对象 F1 为 .555、.562、.618 ，在语言驱动方法里最高。'],
];

function buildDirectory(t) {
  const root = path.resolve(__dirname, '..');
  const tmp = path.join(root, 'tmp');
  mkdirSync(tmp, {recursive: true});
  const dir = mkdtempSync(path.join(tmp, 'explainer-index-'));
  t.after(() => rmSync(dir, {recursive: true}));
  const papers = articles.map(([arxiv_id, published_date, topics, title, lead]) => {
    writeFileSync(path.join(dir, `${arxiv_id}.html`),
      `<p class="eyebrow">图解 · ${topics} · ${published_date}</p><h1>${title}</h1><p class="lead">${lead}</p>`);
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
  return path.join(dir, 'index.html');
}

test('图解目录按主题和关键词筛选后，实际显示的卡片与计数一致', async t => {
  const html = readFileSync(buildDirectory(t), 'utf8');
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

test('默认每行一篇，列表与网格均显示摘要，切换保留筛选，刷新记住视图，手机页面不溢出', async t => {
  const {pathToFileURL} = require('node:url');
  const url = pathToFileURL(buildDirectory(t)).href;
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({viewport: {width: 1280, height: 800}});
  await page.goto(url);
  const rows = page.locator('a.card:visible');
  const positions = () => rows.evaluateAll(links => links.map(el => el.getBoundingClientRect().top));
  const checkSummaries = async (...indices) => {
    const summaries = await rows.locator('p:visible').allInnerTexts();
    const expected = indices.map(i => articles[i][4]);
    assert.deepEqual(summaries, expected.map(text => text.length > 80 ? `${text.slice(0, 80)}…` : text));
    assert.ok(await rows.evaluateAll(cards => cards.every(card => {
      const box = selector => card.querySelector(selector).getBoundingClientRect();
      const summary = box('p');
      return box('h2').bottom <= summary.top && summary.bottom <= box('.meta').top &&
        summary.bottom <= box('time').top;
    })));
  };
  const list = page.getByRole('button', {name: '列表'});
  const grid = page.getByRole('button', {name: '网格'});
  assert.equal(await list.getAttribute('aria-pressed', {timeout: 2000}), 'true');
  assert.equal(new Set(await positions()).size, 3);
  await checkSummaries(0, 1, 2);
  await page.getByRole('button', {name: '追踪 (2)'}).click();
  await page.getByRole('searchbox').fill('2026-12');
  await grid.click();
  assert.equal(await rows.count(), 2);
  await checkSummaries(0, 1);
  assert.equal(new Set(await positions()).size, 1);
  assert.equal(await page.locator('#shown').textContent(), '2');
  assert.equal(await page.getByRole('searchbox').inputValue(), '2026-12');
  await page.reload();
  assert.equal(await grid.getAttribute('aria-pressed'), 'true');
  assert.equal(new Set(await positions()).size, 1);
  await page.setViewportSize({width: 320, height: 820});
  for (const button of [grid, list]) {
    await button.click();
    await checkSummaries(0, 1, 2);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
    assert.equal(new Set(await positions()).size, 3);
  }
  await page.reload();
  assert.equal(await list.getAttribute('aria-pressed'), 'true');
});
