<h1 align="center">Cell AI Research</h1>

<p align="center">
  <a href="README.md" lang="en">English</a> · <strong>简体中文</strong>
</p>

<p align="center">
  检索细胞生物学与 AI 论文，对比研究结果，回到原文核对证据。
</p>

<p align="center">
  <a href="https://github.com/fanweiya/cell-ai-research/releases/latest"><img alt="最新版本" src="https://img.shields.io/github/v/release/fanweiya/cell-ai-research?logo=github&amp;label=release&amp;color=087E83"></a>
  <a href="https://github.com/fanweiya/cell-ai-research/actions/workflows/ci.yml"><img alt="主分支 CI" src="https://github.com/fanweiya/cell-ai-research/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/fanweiya/cell-ai-research/stargazers"><img alt="GitHub 星标数" src="https://img.shields.io/github/stars/fanweiya/cell-ai-research?style=flat&amp;logo=github&amp;color=A86910"></a>
  <a href="LICENSE"><img alt="许可证" src="https://img.shields.io/github/license/fanweiya/cell-ai-research?color=5863AF"></a>
  <br>
  <a href="pyproject.toml"><img alt="Python 3.10 及以上" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href=".github/workflows/ci.yml"><img alt="CI 使用 Node.js 20 和 22" src="https://img.shields.io/badge/Node.js-20%20%7C%2022-397947?logo=nodedotjs&amp;logoColor=white"></a>
  <a href="tests/"><img alt="pytest" src="https://img.shields.io/badge/pytest-076985?logo=pytest&amp;logoColor=white"></a>
  <a href="CLOUDFLARE_DEPLOY.md"><img alt="Cloudflare Pages" src="https://img.shields.io/badge/Cloudflare_Pages-BF5100?logo=cloudflarepages&amp;logoColor=white"></a>
</p>

<p align="center">
  <strong><a href="https://cell-ai-research.pages.dev/">浏览论文</a></strong> ·
  <strong><a href="https://cell-ai-research.pages.dev/explainers/">图解目录</a></strong> ·
  <a href="#对比两篇论文">论文对比</a> ·
  <a href="#本地构建索引">本地运行</a>
</p>

## 对比两篇论文

两篇细胞分割论文给出了相同的分数，它们衡量的是同一件事吗？你可以在论文索引里查看摘要、插图、代码链接和原文片段，核对两篇论文各自使用的数据集与评价方法。

界面使用简体中文，支持检索英文标题和摘要。浏览论文、查看图解和导出题录均无需填写模型密钥。

1. **检索论文**。输入 `segmentation`、arXiv 编号或论文标题。可以按首次提交月份筛选，也可以选择**有代码**或**图解**。
2. **确定对比范围**。在两张论文卡片上勾选**加入对比**，然后点击**对比 / 提问**。如果要讨论全部筛选结果，打开**研究 Copilot**，点击**使用当前筛选**。**全库探索**会在整个索引中查找论文，不受当前页面筛选条件限制。
3. **提出具体问题**。接入模型后，可以试试下方的问题，再沿着回答中的引用核对原文。
4. **保存阅读清单**。点击**导出题录**，将当前讨论范围内的论文保存为 CSV。内容包括 arXiv 编号、中英文标题、日期、任务类型、论文链接和代码仓库地址。

> 请用表格比较这两篇论文的评测数据集、指标和求平均值的方法。每一项都标出原文依据，提供的片段中找不到的信息请标为未知。哪些分数可以直接比较？

## 查看研究证据

| 入口 | 可以核对的内容 |
| --- | --- |
| [图解目录](https://cell-ai-research.pages.dev/explainers/) | 按标题、主题或日期检索，切换列表或网格视图。从图解打开 arXiv 的 HTML 全文或 PDF，核对图表和研究结果。 |
| [原文片段](evidence_export.py) | 有本地原文缓存时，导出程序会给片段编号，并使用文件内容的 SHA-256 摘要前缀命名证据文件。索引中的部分论文只有题录或摘要。 |
| [研究 Copilot](web/copilot.js) | 围绕一篇、多篇论文或整个文献库提问。助手会为本次提问选取相关片段，并标记无法匹配证据的引用。 |
| [代码分析报告](reports/) | [gread 客户端](gread_remote.py) 远程读取关联仓库，报告说明检查了哪些文件。复现论文结果仍需运行代码并进行评测。 |

文本提取可能遗漏章节，也可能改变表格或公式的含义。引用具体结果前，请核对论文原文。站点内置 [KaTeX](vendor/katex/) 资源，可在本地渲染数学公式。

## 本地构建索引

准备 **Python 3.10 及以上版本**和 Git，建议使用虚拟环境。初始化程序需要从 Git 历史读取 [2026 年 11 月 19 日的论文快照](https://github.com/fanweiya/cell-ai-research/commit/df5c5e186ef60e677b265d64006bb3430a5b507f)，请保留完整的提交历史。

```bash
git clone https://github.com/fanweiya/cell-ai-research.git
cd cell-ai-research
python -m pip install -r requirements.txt
python tools/init_papers.py
python -c "from pathlib import Path; Path('explainers').mkdir(exist_ok=True)"
python generate_index.py --offline
python -m http.server 8000 --bind 127.0.0.1
```

打开[本地论文索引](http://127.0.0.1:8000/)，按 Ctrl+C 停止服务。浅克隆需要在初始化前执行 `git fetch --unshallow`。已有 `papers.json` 时，请跳过[初始化命令](tools/init_papers.py)。

**首次运行能看到什么？** 离线构建使用历史快照和仓库已有的缓存，跳过模型调用、图片下载和链接检查。[图解目录](tools/build_explainer_index.py)只收录 `explainers/` 里已经生成的页面，因此首次构建时目录为空。最新论文、配图和已生成的图解可在在线站点查看。

## 配置可选服务

离线构建无需凭据。需要使用在线服务时，如果项目根目录还没有 `.env`，可以复制 [`.env.example`](.env.example) 并改名为 `.env`，按需填写对应配置。

| 用途 | 配置方式 |
| --- | --- |
| 浏览器中的 Copilot | 点击**接口设置**，填写兼容 OpenAI 的接口基础地址、模型名称和可选密钥。客户端会在基础地址后追加 `/chat/completions`。点击**恢复默认**可清除本机自定义配置。 |
| 站点公开默认值 | `CELL_AI_BROWSER_LLM_BASE` 和 `CELL_AI_BROWSER_LLM_MODEL` 会写入生成的网页。请勿在这两个值中包含凭据。 |
| 后端摘要与翻译 | 使用 `CELL_AI_LLM_BASE`、`CELL_AI_LLM_MODEL` 和 `CELL_AI_LLM_API_KEY`。 |
| [论文评分](jev_evaluator.py) | TypeSafe 使用 `TYPESAFE_API_KEY` 或 `JEV_API_KEY`。Codiv 和 SubQ 分别使用 `CODIV_API_KEY` 和 `SUBQ_API_KEY`。Cloudflare Workers AI 使用 `CF_ACCOUNT_ID` 和 `CF_API_TOKEN`。 |

浏览器把 Copilot 自定义配置保存在 `localStorage` 的 `cell-ai-copilot-llm` 中。提问时，浏览器会将问题、选取的上下文和填写的密钥直接发送至配置的接口。发送私人资料前，请核对接口地址。

## 测试与发布

[CI](.github/workflows/ci.yml) 使用 Python 3.10 至 3.12 和 Node.js 20、22 运行测试，并执行 Ruff 检查。安装上面的 Python 依赖后，可在本地运行以下命令。

```bash
python -m pip install pytest pytest-cov ruff
python -m pytest tests/
ruff check .
npm ci
npx playwright-core install --only-shell chromium
npm test
```

发布到 Cloudflare Pages 前，请阅读[部署说明](CLOUDFLARE_DEPLOY.md)与[发布脚本](publish_cf_pages.sh)。脚本需要 Bash、Node.js、Chromium，以及安装在 `~/.cf-pages-publisher/node_modules/.bin/wrangler` 的 Wrangler。在当前终端设置 `CLOUDFLARE_API_TOKEN`、`CLOUDFLARE_ACCOUNT_ID` 和自己的 `CF_PAGES_PROJECT`。核对即将公开的网页、图片与证据文件后，执行 `bash publish_cf_pages.sh`。

## 项目导航

| 模块 | 入口 |
| --- | --- |
| 更新与分析 | [每日更新](daily_site_update.py) · [论文筛选](verified_daily.py) · [分阶段分析](subagent.py) · [补齐分析](backfill_analysis.py) |
| 站点生成 | [页面构建](generate_index.py) · [文本渲染](text_render.py) · [论文列表](web/paper-list.js) · [图解生成](tools/build_explainers.py) |
| 参与项目 | [贡献指南](CONTRIBUTING.md) · [安全说明](SECURITY.md) · [反馈问题](https://github.com/fanweiya/cell-ai-research/issues) |

## 许可证

项目代码采用 [MIT 许可证](LICENSE) © 2026 fanweiya。第三方组件请参阅 [KaTeX](vendor/katex/LICENSE) 和 [explain-paper-html](tools/explain-paper-html/LICENSE) 的许可声明。论文和插图沿用各自的许可条款。
