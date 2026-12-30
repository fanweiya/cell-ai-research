<h1 align="center">Cell AI Research</h1>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md" lang="zh-CN">简体中文</a>
</p>

<p align="center">
  Search cell biology and AI papers, compare published results, and follow claims back to the source.
</p>

<p align="center">
  <a href="https://github.com/fanweiya/cell-ai-research/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/fanweiya/cell-ai-research?logo=github&amp;label=release&amp;color=087E83"></a>
  <a href="https://github.com/fanweiya/cell-ai-research/actions/workflows/ci.yml"><img alt="CI on main" src="https://github.com/fanweiya/cell-ai-research/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/fanweiya/cell-ai-research/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/fanweiya/cell-ai-research?style=flat&amp;logo=github&amp;color=A86910"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/fanweiya/cell-ai-research?color=5863AF"></a>
  <br>
  <a href="pyproject.toml"><img alt="Python 3.10 or later" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href=".github/workflows/ci.yml"><img alt="Node.js 20 and 22 in CI" src="https://img.shields.io/badge/Node.js-20%20%7C%2022-397947?logo=nodedotjs&amp;logoColor=white"></a>
  <a href="tests/"><img alt="pytest" src="https://img.shields.io/badge/pytest-076985?logo=pytest&amp;logoColor=white"></a>
  <a href="CLOUDFLARE_DEPLOY.md"><img alt="Cloudflare Pages" src="https://img.shields.io/badge/Cloudflare_Pages-BF5100?logo=cloudflarepages&amp;logoColor=white"></a>
</p>

<p align="center">
  <strong><a href="https://cell-ai-research.pages.dev/">Browse papers</a></strong> ·
  <strong><a href="https://cell-ai-research.pages.dev/explainers/">Visual explainers</a></strong> ·
  <a href="#compare-two-papers">Compare papers</a> ·
  <a href="#build-the-index-locally">Local setup</a>
</p>

## Compare two papers

Two segmentation papers report the same score. Did they measure the same thing? The index brings together abstracts, figures, code links and source passages so you can check before comparing the numbers.

The live interface is in Simplified Chinese. You can search English titles and abstracts, browse the index and export records without entering a model key.

1. **Find papers.** Search for `segmentation`, an arXiv ID or a title. Filter by submission month or show only papers with code or visual explainers.
2. **Choose a scope.** Check the boxes on two paper cards and open the comparison from the selection bar. To discuss all filtered results, open Copilot and import the current selection of search results. The whole-library option searches the entire index, even when page filters are active.
3. **Ask a specific question.** With a model connected, try the prompt below. Follow the citations to check the supporting text.
4. **Save your reading list.** Use the export button at the top of Copilot to download a CSV of the papers in your discussion. It includes arXiv IDs, titles, dates, tasks, paper URLs and repository links.

> Compare the two papers’ evaluation datasets, metrics and averaging methods in a table. Cite the passage behind each entry. Mark anything missing from the supplied excerpts as unknown. Which scores can I compare directly?

## Explore the evidence

| Resource | What to look for |
| --- | --- |
| [Visual explainers](https://cell-ai-research.pages.dev/explainers/) | Search by title, topic or date. Switch between list and grid views. Open the original arXiv HTML or PDF to verify the figures and results. |
| [Source passages](evidence_export.py) | When cached paper text is available, the exporter numbers passages and names each evidence file with a prefix of its SHA-256 digest. A paper can appear in the index without full-text evidence. |
| [Research Copilot](web/copilot.js) | Ask about one paper, a selection or the whole library. The assistant retrieves a subset of passages for each question and flags citations it cannot match. |
| [Code reports](reports/) | The [gread client](gread_remote.py) inspects linked repositories remotely. These reports describe the files reviewed. Reproducing a reported result still requires running and evaluating the code. |

Extracted text can omit sections or distort tables and equations. Check the original paper before quoting a result. The site bundles [KaTeX](vendor/katex/) for local math rendering.

## Build the index locally

Use **Python 3.10+**, Git and a virtual environment. Keep the full Git history so the initializer can read the [November 19, 2026 snapshot](https://github.com/fanweiya/cell-ai-research/commit/df5c5e186ef60e677b265d64006bb3430a5b507f).

```bash
git clone https://github.com/fanweiya/cell-ai-research.git
cd cell-ai-research
python -m pip install -r requirements.txt
python tools/init_papers.py
python -c "from pathlib import Path; Path('explainers').mkdir(exist_ok=True)"
python generate_index.py --offline
python -m http.server 8000 --bind 127.0.0.1
```

Open [the local index](http://127.0.0.1:8000/). Stop the server with Ctrl+C. If you have a shallow clone, run `git fetch --unshallow` before initialization. Skip [the initializer](tools/init_papers.py) when `papers.json` already exists.

On a fresh checkout, the offline build reads the committed snapshot and caches. It makes no model calls, downloads no images, and checks no links. The [explainer catalog](tools/build_explainer_index.py) lists pages already in `explainers/`. A fresh checkout has none, so the catalog starts empty. The live site has the current collection, figures, and prebuilt explainers.

## Configure optional services

The offline build needs no credentials. For online tasks, copy [`.env.example`](.env.example) to `.env` if you do not have one. Set only the variables you use.

| Purpose | Configuration |
| --- | --- |
| Browser Copilot | Open the connection settings at the top of Copilot. Enter an OpenAI-compatible base URL, a model name and an optional key. The client appends `/chat/completions` to the base URL. Restore the defaults to clear your local settings. |
| Public site defaults | `CELL_AI_BROWSER_LLM_BASE` and `CELL_AI_BROWSER_LLM_MODEL` appear in the generated page. Keep credentials out of both values. |
| Backend summaries and translations | `CELL_AI_LLM_BASE`, `CELL_AI_LLM_MODEL` and `CELL_AI_LLM_API_KEY`. |
| [Paper scoring](jev_evaluator.py) | TypeSafe uses `TYPESAFE_API_KEY` or `JEV_API_KEY`. Codiv and SubQ use `CODIV_API_KEY` and `SUBQ_API_KEY`. Cloudflare Workers AI uses `CF_ACCOUNT_ID` and `CF_API_TOKEN`. |

The browser stores Copilot overrides in `localStorage` under `cell-ai-copilot-llm`. It sends questions, selected context and any supplied key directly to the configured endpoint. Check the address before sending private material.

## Test and publish

[CI](.github/workflows/ci.yml) runs Python tests on 3.10–3.12, Node.js tests on 20 and 22, and Ruff checks. To run the checks locally, install the Python requirements above, then use the following commands.

```bash
python -m pip install pytest pytest-cov ruff
python -m pytest tests/
ruff check .
npm ci
npx playwright-core install --only-shell chromium
npm test
```

For Cloudflare Pages, review the [deployment guide](CLOUDFLARE_DEPLOY.md) and [publishing script](publish_cf_pages.sh). The script expects Bash, Node.js, Chromium and Wrangler at `~/.cf-pages-publisher/node_modules/.bin/wrangler`. Set `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` and your own `CF_PAGES_PROJECT` in the shell before running `bash publish_cf_pages.sh`. Review the generated pages, figures and evidence files before making them public.

## Project guide

| Area | Entry points |
| --- | --- |
| Updates and analysis | [Daily updates](daily_site_update.py) · [Paper selection](verified_daily.py) · [Analysis stages](subagent.py) · [Backfill](backfill_analysis.py) |
| Site generation | [Page builder](generate_index.py) · [Text rendering](text_render.py) · [Paper list](web/paper-list.js) · [Explainer builder](tools/build_explainers.py) |
| Community | [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Issues](https://github.com/fanweiya/cell-ai-research/issues) |

## License

Project code is available under the [MIT License](LICENSE) © 2026 fanweiya. See the notices for [KaTeX](vendor/katex/LICENSE) and [explain-paper-html](tools/explain-paper-html/LICENSE). Papers and figures retain their respective licenses.
