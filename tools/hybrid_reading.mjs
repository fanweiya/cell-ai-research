import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';
import { renderFormula } from './explainer_math.mjs';
import { find, parseHtml, serialize, textOf } from './visual-explainer/plugins/visual-explainer/kit/html.mjs';

export function prepareReading(source, root, standalone) {
  const [html] = find(parseHtml(source), node => node.name === 'html');
  if (!Object.hasOwn(html?.attrs ?? {}, 'data-reading')) {
    if (standalone) throw new Error('✗ 独立导出需要 OpenPaper 图解源稿');
    return { source, hybrid: false };
  }
  const args = ['-m', 'tools.hybrid_reading'];
  if (standalone) args.push('--standalone');
  const env = { ...process.env, PYTHONIOENCODING: 'utf-8' };
  delete env.PYTHONPATH;
  const result = spawnSync(env.CELL_AI_PYTHON || 'python3', args, {
    input: source, encoding: 'utf8', cwd: root, env, maxBuffer: 64 * 1024 * 1024,
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    console.error(`✗ ${result.stderr.trim().split('\n').at(-1) || result.signal}`);
    throw new Error('论文来源或页面结构校验未通过');
  }
  return { source: result.stdout, hybrid: true };
}

function enableLesson() {
  for (const image of document.querySelectorAll('figure[data-original] img, aside[data-paper-preview] img')) {
    const label = image.closest('[data-preview-kind="page"]') ? '高清图页' : '高清原图';
    const trigger = image.closest('a') ?? document.createElement('button');
    if (trigger.tagName === 'BUTTON') {
      trigger.type = 'button';
      image.replaceWith(trigger);
      trigger.append(image);
    }
    trigger.className = 'original-zoom';
    trigger.title = `查看${label}`;
    trigger.setAttribute('aria-haspopup', 'dialog');
    trigger.setAttribute('aria-label', `查看${label}：${image.alt}`);
    trigger.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      const viewer = document.createElement('dialog');
      viewer.className = 'original-view';
      viewer.setAttribute('aria-label', label);
      const bar = document.createElement('form');
      bar.method = 'dialog';
      const close = document.createElement('button');
      close.textContent = '关闭';
      bar.append(`${image.naturalWidth} × ${image.naturalHeight} · 滑动查看`, close);
      const scroll = document.createElement('div');
      scroll.tabIndex = 0;
      scroll.append(image.cloneNode());
      viewer.append(bar, scroll);
      viewer.addEventListener('close', () => viewer.remove(), { once: true });
      document.body.append(viewer);
      viewer.showModal();
    });
  }
  document.querySelectorAll('figure[data-compare], [data-replay]').forEach((group, index) => {
    const replay = group.hasAttribute('data-replay');
    const panels = Array.from(group.querySelectorAll(replay ? ':scope > div[data-step]' : ':scope > div[data-case]'));
    const controls = document.createElement('div');
    controls.className = replay ? 'replay-controls' : 'compare-controls';
    controls.setAttribute('role', 'group');
    controls.setAttribute('aria-label', replay ? '回放案例步骤' : '选择实验对照');
    const select = active => panels.forEach((panel, i) => {
      panel.hidden = i !== active;
      controls.children[i].setAttribute('aria-pressed', String(i === active));
    });
    panels.forEach((panel, i) => {
      panel.id ||= `lesson-${index}-${i}`;
      panel.setAttribute('aria-live', 'polite');
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = replay ? `${i + 1}. ${panel.dataset.step}` : panel.dataset.case;
      button.setAttribute('aria-controls', panel.id);
      button.addEventListener('click', () => select(i));
      button.addEventListener('keydown', event => {
        if (!['ArrowRight', 'ArrowLeft'].includes(event.key)) return;
        event.preventDefault();
        const next = (i + (event.key === 'ArrowRight' ? 1 : -1) + panels.length) % panels.length;
        select(next);
        controls.children[next].focus();
      });
      controls.append(button);
    });
    group.prepend(controls);
    select(0);
  });
  for (const q of document.querySelectorAll('[data-quiz-question]')) {
    const choices = q.querySelectorAll(':scope > button');
    const answer = q.querySelector(':scope > button[data-correct]');
    const feedback = q.querySelector('.feedback');
    const verdict = document.createElement('strong');
    feedback.prepend(verdict);
    for (const choice of choices) {
      choice.type = 'button';
      choice.setAttribute('aria-pressed', 'false');
      choice.addEventListener('click', () => {
        for (const option of choices) {
          option.classList.toggle('correct', option === answer);
          option.classList.toggle('wrong', option === choice && choice !== answer);
          option.setAttribute('aria-pressed', String(option === choice));
        }
        feedback.hidden = false;
        verdict.textContent = choice === answer ? '回答正确。' : `正确答案：${answer.textContent.trim()}。`;
      });
    }
  }
  for (const item of document.querySelectorAll('.stage-list li[data-ref]')) {
    item.addEventListener('focus', () => {
      const node = document.querySelector(`svg .ve-n[data-ref="${item.dataset.ref}"]`);
      const frame = node.closest('.frame');
      const rect = node.getBoundingClientRect();
      frame.scrollLeft += rect.left + rect.width / 2 - frame.getBoundingClientRect().left - frame.clientWidth / 2;
    });
  }
}

export function finishReading(html) {
  const doc = parseHtml(html);
  const [head] = find(doc, n => n.name === 'head');
  const [body] = find(doc, n => n.name === 'body');
  for (const link of find(head, n => n.name === 'link' && n.attrs.href?.startsWith('https://fonts.'))) link.html = '';
  // OpenPaper 控制全页，Visual Explainer 只提供图形及节点联动。
  const styles = readFileSync(new URL('./openpaper.css', import.meta.url), 'utf8');
  const diagrams = readFileSync(new URL('./visual-explainer/plugins/visual-explainer/kit/kit.js', import.meta.url), 'utf8');
  for (const node of find(head, n => n.name === 'style' && 'data-ve-kit' in n.attrs)) node.html = '';
  for (const node of find(body, n => n.name === 'script' && 'data-ve-kit' in n.attrs)) node.html = '';
  for (const node of find(doc, n => Object.hasOwn(n.attrs ?? {}, 'data-tex'))) {
    node.children = [{ html: renderFormula(node.name, textOf(node)) }];
  }
  head.children.unshift({ html: `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">` });
  head.children.push({ html: `<style data-openpaper>${styles}</style>` });
  body.children.push({ html: `<script data-ve-kit>${diagrams}</script><script>(${enableLesson.toString()})();</script>` });
  return serialize(doc);
}

export async function verifyReading(file, root, standalone) {
  if (standalone) {
    const env = { ...process.env, TMPDIR: resolve(root, 'tmp'), PYTHONIOENCODING: 'utf-8' };
    delete env.PYTHONPATH;
    const result = spawnSync(env.CELL_AI_PYTHON || 'python3', ['tools/explain-paper-html/scripts/verify_explanation.py', file], {
      cwd: root, env, encoding: 'utf8',
    });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error(`✗ OpenPaper 校验失败：${result.stdout}${result.stderr}`);
  }
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, reducedMotion: 'reduce' });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (/^https?:/.test(r.url())) errors.push('检测到外部请求'); });
    await page.goto(pathToFileURL(file).href);
    await page.evaluate(async () => {
      await Promise.all(Array.from(document.images, img => img.decode()));
      const images = document.querySelectorAll('figure[data-original] img, aside[data-paper-preview] img');
      const controls = document.querySelectorAll('figure[data-original] .original-zoom, aside[data-paper-preview] .original-zoom');
      if (images.length !== controls.length || Array.from(images).some((img, i) => img.closest('.original-zoom') !== controls[i])) {
        throw new Error('论文图片与放大入口不匹配');
      }
      for (const node of document.querySelectorAll('pre, [data-tex]')) {
        if (!node.hasAttribute('data-tex')) {
          if (!node.querySelector('code') && /\\[a-zA-Z]{2,}|[_^]\{/.test(node.textContent)) throw new Error('独立公式缺少 data-tex');
          continue;
        }
        const math = node.querySelector('math');
        const annotation = math?.querySelector('annotation[encoding="application/x-tex"]');
        if (!annotation?.textContent.trim() || !math.querySelector('semantics > :not(annotation)') ||
            math.matches('[display="block"]') !== node.matches('pre')) throw new Error('数学公式没有正常显示');
      }
      if (!document.querySelector('figure[data-compare] .compare-controls button')) throw new Error('实验对照缺少按钮');
      if (!document.querySelector('.replay-controls button')) throw new Error('案例回放缺少按钮');
      const ids = Array.from(document.querySelectorAll('[id]'), node => node.id);
      if (new Set(ids).size !== ids.length) throw new Error('页面存在重复的 ID');
      for (const a of document.querySelectorAll('a[href^="#"]')) {
        if (!document.getElementById(a.hash.slice(1))) throw new Error(`页内链接无效：${a.hash}`);
      }
    });
    for (const width of [390, 1366]) {
      await page.setViewportSize({ width, height: 880 });
      for (const zoom of await page.locator('figure[data-original] .original-zoom, aside[data-paper-preview] .original-zoom').all()) {
        await zoom.click();
        const viewer = page.locator('dialog.original-view[open]');
        const full = viewer.locator('img');
        if (!await full.evaluate(async img => {
          await img.decode();
          return img.clientWidth === img.naturalWidth && img.clientHeight === img.naturalHeight
            && document.documentElement.scrollWidth <= innerWidth + 1;
        })) throw new Error(`✗ ${width}px 高清原图尺寸或页面宽度异常`);
        await viewer.locator('button').click();
        if (await viewer.count()) throw new Error('✗ 高清原图未关闭');
      }
      for (const group of await page.locator('figure[data-compare], [data-replay]').all()) {
        const buttons = await group.locator('.compare-controls button, .replay-controls button').all();
        if (buttons.length < 2) throw new Error('✗ 请检查案例或实验选项数量');
        for (const button of buttons) {
          await button.click();
          const [visible] = await group.locator('[data-case]:visible, [data-step]:visible').evaluateAll(nodes => nodes.length === 1 ? [nodes[0].id] : []);
          if (!visible || visible !== await button.getAttribute('aria-controls')) throw new Error('✗ 案例或实验切换无效');
          if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)) throw new Error(`✗ ${width}px 页面横向溢出`);
        }
      }
      for (const question of await page.locator('[data-quiz-question]').all()) {
        const wrong = question.locator('button:not([data-correct])').first();
        const answer = question.locator('button[data-correct]');
        await wrong.click();
        if (!await question.locator('.wrong').isVisible() || !await question.locator('.correct').isVisible()
            || !await question.locator('.feedback').isVisible()) throw new Error('✗ 测验缺少答案或解释');
        await answer.click();
        if (await question.locator('.wrong').count() || !await question.locator('.correct[aria-pressed=true]').isVisible()) throw new Error('✗ 重新答题无效');
      }
    }
    if (errors.length) throw new Error(`✗ ${errors.join('；')}`);
  } finally {
    await browser.close();
  }
}
