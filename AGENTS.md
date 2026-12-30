# Repository agent guide

Read [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [Spec Kit guide](docs/SPEC-KIT.md). For nontrivial development use the project constitution and scoped specs. Preserve CI and public-evidence boundaries; publish only under approved release procedure. Do not add secrets or private project information to any public artifact.

本文件是本仓的取舍总纲。细节正主：功能与运行在 README.md，贡献与提交规范在
CONTRIBUTING.md，安全报告在 SECURITY.md，部署在 CLOUDFLARE_DEPLOY.md。
与细节文档冲突时以细节文档为准并回来改这里；原则之间冲突时按编号小的优先。

## 原则（带优先级）

1. **结论必须对应原文切片**：每条关键结论要有原文出处锚点。证据切片由 evidence_export.py 生成到 data/evidence/，含段落原文、元数据与 SHA-256 指纹；Copilot 回答自动注入切片证据并支持跳转定位。没有切片支撑的推断不写成结论。
2. **无证据不入库**：文献入库走四阶段评测（任务贡献、算法推导、免克隆代码评估、批判性局限），阶段缺失用 backfill_analysis.py 增量补偿，不跳过、不拿摘要冒充评测。
3. **代码评估免克隆**：GitHub 仓库审计经 gread_remote.py 远程树形遍历与关键模块解析，不下载大体积仓库；评的是可复现性、模块完整度与环境依赖，不凭 README 自报。
4. **密钥不进代码、不进页面**：凭据只走 .env 或环境变量；公开站点不嵌入任何密钥，访客 Copilot 密钥存浏览器 localStorage 直连其接口，后端流水线密钥与访客配置完全隔离。
5. **展示数据入库前校验**：data/translations.json 提交前必跑 tools/validate_translations.py --since HEAD，校验不过不提交；提交信息列全本次新增论文编号，不只写其中几条。
6. **快速失败**：异常在出现位置终止并给出明确提示，不静默回退、不吞错（CONTRIBUTING 代码规范）。
7. **落盘原子化**：审计与分析结果落盘走读盘合并加原子写，要点先过结构校验再入库，避免半成品覆盖已有数据。

## 构建与验证

- Python 测试：`pytest tests/`（或 `python -m unittest discover -s tests`）；前端测试：`npm test`（node --test tests/*.test.cjs）；静态检查：`ruff check .`。
- CI（.github/workflows/ci.yml）三路：Node 20.x/22.x 跑 npm test，Python 3.10/3.11/3.12 跑 pytest，另有 ruff 检查。
- 本地构建门户：`python generate_index.py --offline` 生成单页 index.html；发布走 `bash publish_cf_pages.sh` 到 Cloudflare Pages。
- 提交用约定式提交（feat/fix/docs/test/refactor）。

## 成功标准（基线/护栏，待实测补数）

- 护栏：CI 三路全绿才合并；翻译缓存校验不过不入库。
- 待测：文献覆盖率、四阶段评测完整率、结论切片对应率、更新时效（预印本出现到入库的延迟），尚无基线数字。
