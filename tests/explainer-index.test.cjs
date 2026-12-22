const {test} = require('node:test');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');
const {pathToFileURL} = require('node:url');

// 摘取三篇图解的日期栏、标题和导语，保留原文中分隔符两侧的空格。
const articles = [
  ['2612.17965v1', '2026-12-11', '检测/追踪', 'AuraID 2.0 把图像判读与仪器控制接进同一轮采集',
    '多模态智能体读入图像与谱图，判断测量质量并找出感兴趣区域，再把结果变成下一次采集动作，由计算机操作代理或仪器接口执行。摘要将这套循环用在四类表征平台上。'],
  ['2612.16492v1', '2026-12-10', '分割/追踪', '合成视频加时间修正让电镜纳米颗粒分割更稳定',
    '只标一帧真实电镜图，让物理模拟补出其余帧的掩膜，再用相邻三帧复查颗粒是否真的出现或消失。模型由此学会分割形状不一的颗粒，并跨帧保住同一颗粒的身份。'],
  ['2612.14557v1', '2026-12-09', '分割 / 组织病理', '视觉语言模型反复修正一整份实例集合，细胞核分割在三个基准上成为最准的语言驱动方法',
    'PathClick 把「用一句话指定要分割什么」写成实例集合的逐步构建与修正。一个视觉语言模型读请求与当前的掩膜轮廓，每步只发一条文本动作，冻结的分割器产出像素。三个细胞核基准上它的对象 F1 为 .555、.562、.618，在语言驱动方法里最高。'],
];

const originals = [
  'Owl-AuraID 2.0: An Intelligent System for Scientific Understanding and Closed-Loop Instrumentation',
  'HetNanoSAM2: Foundation Model-Based Nanoparticle Segmentation and Tracking for Nanomanufacturing',
  'PathClick: Segmenting Every Instance in Pathology Images by Learning Where to Click',
];

function buildDirectory(t, rows = articles, titles = originals) {
  const root = path.resolve(__dirname, '..');
  const tmp = path.join(root, 'tmp');
  mkdirSync(tmp, {recursive: true});
  const dir = mkdtempSync(path.join(tmp, 'explainer-index-'));
  t.after(() => rmSync(dir, {recursive: true}));
  const papers = rows.map(([arxiv_id, published_date, topics, title, lead], index) => {
    writeFileSync(path.join(dir, `${arxiv_id}.html`),
      `<header><p class="eyebrow">图解 · ${topics} · ${published_date}</p><h1>${title}</h1><p class="lead">${lead}</p></header>`);
    return {arxiv_id, published_date, title: titles[index]};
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

test('图解目录使用论文原题的译名，支持中英文题名和摘要末句检索', async t => {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.setContent(readFileSync(buildDirectory(t), 'utf8'));
  assert.deepEqual(await page.locator('.card h2').allInnerTexts(), [
    'Owl-AuraID 2.0：面向科学理解与闭环仪器控制的智能系统',
    'HetNanoSAM2：面向纳米制造的基于基础模型的纳米颗粒分割与追踪',
    'PathClick：通过学习点击位置分割病理图像中的每个实例',
  ]);
  for (const query of ['学习点击位置', 'Learning Where to Click', '在语言驱动方法里最高']) {
    await page.getByRole('searchbox').fill(query);
    assert.deepEqual(await page.locator('.card:visible a').evaluateAll(links => links.map(a => a.getAttribute('href'))),
      ['2612.14557v1.html']);
  }
});

test('图解目录按主题和关键词筛选后，实际显示的卡片与计数一致', async t => {
  const html = readFileSync(buildDirectory(t), 'utf8');
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.setContent(html);
  const check = async (...indices) => {
    const links = await page.locator('.card:visible a').evaluateAll(cards => cards.map(c => c.getAttribute('href')));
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

test('应用分类覆盖题名、导语和译文，可与研究主题及搜索同时使用', async t => {
  const rows = [
    ['2611.01850v1', '2026-11-01', '分割/分类', '图像与掩膜能互相对上，形态学却在四个视角上都不一致',
      '论文要求同一份生成结果在提示词、图像外观、实例掩膜与真实群体四个表征上说出同一套生物学状态。LIVECell 上密度与汇合度四处吻合，形态学四处都不吻合。'],
    ['2608.29253v1', '2026-08-29', '分割', '把每个细胞查询分成三份再融合，重叠细胞分割的 AP 升到 65.9',
      'QCell 在 MaskDINO 的查询上加了两处改动：把每个查询分解成完整、可见、被遮三份，再融合回一个；让同一细胞的查询彼此靠拢，相邻细胞的查询相互推开。ISBI2014 上 AP 从 63.7 升到 65.9。'],
    ['2601.23007v1', '2026-01-30', '检测/分类', '分开训练两位标注者的检测器，集成后置信度更可信',
      '两位专家标注同一批类器官图像，一位每图标出约 60 个，另一位约 40 个，两人的平均 F1 只有 0.63。把两套标注混在一起训练，冲突被折中，模型对模糊目标照样给出高分；为每位专家各训一组模型再合并，分歧会直接压低这些目标框的置信度（模型给每个框的把握分数）。'],
  ];
  const titles = [
    'Biological Congruence: Evaluating Microscopy Generation Across Representations',
    'QCell: Recombining and Aligning Cell Queries for Overlapping Instance Segmentation',
    'Leveraging Multi-Rater Annotations to Calibrate Object Detectors in Microscopy Imaging',
  ];
  const url = pathToFileURL(buildDirectory(t, rows, titles)).href;
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.goto(url + '?app=organoid');
  const check = async (...indices) => {
    const links = await page.locator('.card:visible a').evaluateAll(a => a.map(link => link.getAttribute('href')));
    assert.deepEqual(links, indices.map(i => `${rows[i][0]}.html`));
    assert.equal(await page.locator('#shown').innerText(), String(indices.length));
    assert.equal(await page.locator('#empty').isVisible(), !indices.length);
  };
  await check(1, 2);
  assert.equal(await page.getByRole('button', {name: '类器官 (2)'}).getAttribute('aria-pressed'), 'true');
  await page.getByRole('button', {name: '分割 (2)', exact: true}).click();
  await check(1);
  await page.getByRole('searchbox').fill('QCell');
  await page.getByRole('button', {name: '网格'}).click();
  await check(1);
  await page.getByRole('button', {name: '汇合度 (1)'}).click();
  await check();
  await page.getByRole('searchbox').fill('');
  await check(0);
  await page.getByRole('button', {name: '不限应用'}).click();
  await check(0, 1);
  await page.locator('#chips [data-topic=""]').click();
  await check(0, 1, 2);
  await page.getByRole('searchbox').fill('类器官');
  await check(1, 2);
});

test('默认每行一篇，列表与网格均显示摘要，切换保留筛选，刷新记住视图，手机页面不溢出', async t => {
  const url = pathToFileURL(buildDirectory(t)).href;
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({viewport: {width: 1280, height: 800}});
  await page.goto(url);
  const rows = page.locator('.card:visible');
  const positions = () => rows.evaluateAll(links => links.map(el => el.getBoundingClientRect().top));
  const checkSummaries = async (...indices) => {
    const summaries = await rows.locator('p:visible').allTextContents();
    assert.deepEqual(summaries, indices.map(i => articles[i][4]));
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

test('长摘要在目录内展开和收起，短摘要完整展示，标题仍能打开图解', async t => {
  const url = pathToFileURL(buildDirectory(t)).href;
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({viewport: {width: 375, height: 812}});
  await page.goto(url);
  const paragraphs = page.locator('.card p');
  assert.deepEqual(await paragraphs.allTextContents(), articles.map(row => row[4]));
  assert.equal(await paragraphs.first().innerText(), articles[0][4]);
  const full = articles[2][4];
  const brief = await paragraphs.last().innerText();
  assert.ok(brief.length > 0 && brief.length < full.length && full.startsWith(brief));
  assert.match(brief, /。$/);
  const more = page.getByRole('button', {name: '展开摘要'});
  assert.equal(await more.count(), 1);
  assert.equal(await more.getAttribute('aria-expanded'), 'false');
  await more.click();
  assert.equal(page.url(), url);
  assert.equal(await paragraphs.last().innerText(), full);
  await page.getByRole('button', {name: '网格'}).click();
  assert.equal(await paragraphs.last().innerText(), full);
  const less = page.getByRole('button', {name: '收起摘要'});
  assert.equal(await less.getAttribute('aria-expanded'), 'true');
  await less.press('Enter');
  assert.equal(await paragraphs.last().innerText(), brief);
  await more.press('Space');
  assert.equal(await paragraphs.last().innerText(), full);
  await page.getByRole('link', {name: /PathClick/}).click();
  await page.waitForURL(new URL('2612.14557v1.html', url).href);
});
