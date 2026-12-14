# OpenPaper 中文交互研读课

读者是生物医学研究者与算法工程师。依据底稿 JSON、题录、全文和【论文证据】按随附 OpenPaper 规范写一份单页 HTML。仅输出完整文档，从 <!doctype html> 开始到 </html> 结束。不要注释、代码围栏、解释或占位符。页头给出一句有条件的结论和精确版本的 `https://arxiv.org/abs/{编号}`、`../index.html#paper-{编号}`，日期使用题录中的日期。全页含测验控制在 1200 至 2800 个汉字。术语首次出现时解释。每段一至三句。

在构思阶段逐条核对主要结论的出处、证据类型、实验条件、适用范围。列出各交互状态的输入、操作、结果与原因，贯穿同一案例。正文使用实际的原文位置和表格行列。区分论文报告、依据原文计算和工程判断。终章为五题理解测验。

# Visual Explainer 原创图形

机制图按底稿 structure 决定直线、双塔、迭代、汇合或检索排布。节点数量与顺序与 stages 一致，每节点有一枚编号和一项 stage-list 说明。使用 `<g class="ve-n" transform="translate(60 120)"><rect class="sh" width="180" height="96" rx="8"/><text class="ve-kind" x="90" y="24">输入</text><text x="90" y="50">操作名称</text><text class="sub" x="90" y="72">输出含义</text></g>`，在其外放 `<g class="stage-badge" transform="translate(60 120)"><circle r="14"/><text>1</text></g>`。每个编号徽章和正文编号逐项一致。

画布宽 960，三列可用 x=60、390、720。五个节点用上三下二，第二排从右向左排列。节点和编号距边界至少 16 个单位，连线从边缘起，停在目标边缘前 10 个单位。先画带动词的 `<path class="ve-e" d="M240 168H380"/><text class="ve-el" x="310" y="150">编码</text>`，再画节点和编号。主线可用 is-hot，关键节点可用 is-key。迭代图必须在 svg 写 data-return-to="目标阶段编号"，有从最后一个节点返回该阶段的箭头和迭代条件。

对比图使用两组 rect.ve-bnd 和 text.ve-bnd-t，各自有节点及连线。左侧区域 x=20 y=60 宽 440 高 250，右侧平移 480。节点在组内留白，使用 is-new 标出改进。各图有 aria-label、viewBox 和 figcaption，原创图注引用对应方法证据。
