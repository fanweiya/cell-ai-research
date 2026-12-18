import { execFileSync } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, rename, rm, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { renderPage, prepareRenderedHtml } from './visual-explainer/plugins/visual-explainer/kit/render.mjs';
import { lookAt, lookLines } from './visual-explainer/plugins/visual-explainer/kit/look.mjs';
import { auditPages } from './explainer_geometry.mjs';
import { prepareDiagrams } from './explainer_layout.mjs';
import { fitPage } from './explainer_fit.mjs';
import { finishReading, prepareReading, verifyReading } from './hybrid_reading.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const [source, option, output, mode] = process.argv.slice(2);
if (!source || option !== '-o' || !output || process.argv.length > 6 || (mode && mode !== '--standalone') || resolve(source) === resolve(output)) {
  throw new Error('用法：node tools/render_explainer.mjs <源文件> -o <成品文件> [--standalone]');
}
const raw = await readFile(source, 'utf8');
const reading = prepareReading(raw, root, mode === '--standalone');
const result = renderPage(prepareDiagrams(reading.source), { root, models: false });
if (!result.kit) throw new Error('✗ 页面缺少 data-ve-kit');
for (const warning of result.warnings) console.log(`⚠ ${warning}`);
if (result.errors.length) {
  for (const issue of result.errors) console.error(`✗ ${issue}`);
  process.exitCode = 1;
} else {
  // 与 explainers 同级，保证 ../data/ 下的原图地址在校验时有效。
  const dir = resolve(root, 'tmp');
  await mkdir(dir, { recursive: true });
  const draft = resolve(dir, `explainer-${randomUUID()}.html`);
  try {
    const html = prepareRenderedHtml(result.html);
    const env = { ...process.env, PYTHONIOENCODING: 'utf-8' };
    delete env.PYTHONPATH;
    const args = ['-m', 'tools.build_explainer_index', '--fulltext', createHash('sha256').update(raw).digest('hex'), mode ?? '--site'];
    const page = execFileSync(env.CELL_AI_PYTHON || 'python3', args, {
      cwd: root, env, input: reading.hybrid ? finishReading(html) : html, maxBuffer: 64 * 1024 * 1024,
    });
    await writeFile(draft, page, { flag: 'wx' });
    const [report] = await auditPages([draft], { checkLinks: true, prepare: fitPage });
    if (reading.hybrid) await verifyReading(draft, root, mode === '--standalone');
    for (const issue of report.problems) console.error(`✗ ${issue}`);
    const layout = await lookAt(draft, { sheet: false });
    if (layout.skipped) throw new Error(`✗ 浏览器校验未完成：${layout.skipped}`);
    for (const line of lookLines(layout)) console.log(line);
    if (report.problems.length || layout.problems.length) {
      process.exitCode = 1;
    } else {
      await rename(draft, output);
      console.log(`✓ ${output}，结构图 ${report.diagrams} 张，节点 ${report.nodes} 个`);
    }
  } finally {
    await rm(draft, { force: true });
  }
}
