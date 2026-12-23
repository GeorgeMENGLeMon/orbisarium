# 技术库与 Skills 选型登记

2026-12-23 · 参考清单。使用前看本分支的依赖与调用方。列入此表不表示已安装、启用、授权运行或接受其默认规则。现有本机资源另见 [orbisarium-dev](../.agents/skills/orbisarium-dev/SKILL.md)。Cloud 没有本机技能目录保证，关键操作保留仓库相对路径及离线样例。

## 组件、动效、图和研究算法

| 能力 | 来源与参考实现 | 在本项目怎样决定 |
| --- | --- | --- |
| 现有工程 | [React](https://react.dev/reference/react) · [Vite](https://vite.dev/guide/) · [Modern Web Guidance](https://github.com/GoogleChrome/modern-web-guidance) | 本机使用 React 19.3、Vite 8.3。现有 Lucide、React Markdown、rehype-sanitize 与原生 CSS 先保留。平台指南用于兼容、焦点、转场与可访问性 |
| 人名输入与下拉层 | [React Aria](https://react-aria.adobe.com/ComboBox) · [Radix Primitives](https://www.radix-ui.com/primitives/docs/overview/introduction) · [shadcn 设计实践](https://github.com/openai/plugins/tree/main/plugins/build-web-apps/skills/shadcn-best-practices) | 先验中文输入法、同名候选、键盘返回、焦点陷阱。优先评估 React Aria 组合框，避免引入多套重叠组件 |
| 过渡与交互 | [Motion](https://motion.dev/docs/react-accessibility) · [React View Transitions](https://github.com/vercel-labs/agent-skills/tree/main/skills/react-view-transitions) | 比较现有 ArrivalList 锚点、打断、折叠和低动态。仅共享布局或复杂退出需要时增加依赖 |
| 长列表 | [TanStack Virtual](https://tanstack.com/virtual/latest/docs/introduction) | 先测千条以上变高列表、返回锚点与键盘遍历，正文不要为了虚拟化失去原文定位 |
| 关系图 | [Cytoscape.js](https://js.cytoscape.org/) · [React Flow 标签](https://reactflow.dev/examples/edges/edge-label-renderer) · [工具栏](https://reactflow.dev/examples/edges/edge-toolbar) · [D3 力导图](https://observablehq.com/@d3/force-directed-graph/2) | 现有 EntityGraphCanvas 与 entityGraphLayout 先做标签避让测试。编辑器、图分析和视觉布局分别评估 |
| 检索与别名 | [SQLite FTS5](https://www.sqlite.org/fts5.html) · [rank_bm25](https://github.com/dorianbrown/rank_bm25) · [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) | 同一中文、缩写及同名集测试。模糊匹配只提候选，不归并身份 |
| 选读与融合 | [MMR 原论文](https://www.cs.cmu.edu/afs/cs/Web/People/jgc/publication/MMR_DiversityBased_Reranking_SIGIR_1998.pdf) · [RRF](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion) · [scikit-learn TF-IDF](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html) | 各自对照现有 Kernel。先按原始事件聚类，再量独立来源和反例是否被挤走 |
| 重排与评测 | [Sentence Transformers](https://github.com/huggingface/sentence-transformers) · [BEIR](https://github.com/beir-cellar/beir) · [nDCG](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.ndcg_score.html) · [NetworkX](https://github.com/networkx/networkx) | 先做离线标注，再考虑跨语言重排与路径分析。没有人工标签时不声称推荐准确率提高 |
| Agent | [Codex SDK](https://developers.openai.com/codex/sdk/) · [Agents API](https://developers.openai.com/api/docs/guides/agents-api/architecture) · [Agents SDK](https://github.com/openai/openai-agents-python/tree/main/examples/agent_patterns) · [Responses function calling](https://developers.openai.com/api/docs/guides/function-calling/) | 开发用 Codex，产品由应用授权工具。独立 SDK 环境已有离线试验。接入缺口见 [Agent 路径](../.agents/skills/orbisarium-dev/references/agents.md) |
| 验证 | [Vitest](https://vitest.dev/) · [Testing Library](https://testing-library.com/) · [Playwright](https://playwright.dev/) · [pytest](https://docs.pytest.org/) | 单元、交互、真实打包页面、后端契约分别验。全链路验收不得由截图数量替代 |

## 新增的技能与工程参考

本轮直接核过以下仓库树。括号内是盘点时提交前缀，可据此回溯。没有批量安装第三方 Skill。技能来源、仓库脚本、访问权限和凭据要求分别审查。

| 来源 | 优先查什么 | 对应任务 |
| --- | --- | --- |
| [Codex Skills](https://github.com/openai/skills/tree/main/skills/.curated) · 49f948faa | figma-create-design-system-rules、figma-code-connect-components、figma-generate-library、figma-implement-design、gh-fix-ci | 设计变量、稿件与组件对应、交付检查。核实目标仓库是否已有同名能力 |
| [OpenAI Plugins](https://github.com/openai/plugins/tree/main/plugins) · 7c2121373 | build-web-apps 中 frontend-app-builder、frontend-testing-debugging、react-best-practices；product-design 中 research、audit、design-qa | 区分采集、探索、实现和回归。按任务加载 |
| [Claude Skills](https://github.com/anthropics/skills/tree/main/skills) · 719bc4d77 | frontend-design、webapp-testing、mcp-builder、skill-creator、doc-coauthoring | 交互验证、受控工具协议、技能描述和用例设计。当前产品无须切换模型 |
| [Cursor 插件](https://github.com/cursor/plugins) · 48669ee25 | [pstack](https://cursor.com/marketplace/cursor/pstack) 中 how、arena、blast-radius、create-verification-skill、maintain-verification-skill、benchmark-checklist。另有 [Claude Code 适配](https://github.com/cursor/plugins/tree/main/harness/pstack/claude-code) | 做改动影响分析、比较两版粗稿、按任务建验收地图。上游模型、并行和自动化规则不随参考引入 |
| [Lauren Tan / poteto](https://github.com/poteto) | [verification-skill-example](https://github.com/poteto/verification-skill-example) d5abe70d0、[how](https://github.com/poteto/how) b1ef42969、[noodle](https://github.com/poteto/noodle) 82d2921c5、[brainmaxxing](https://github.com/poteto/brainmaxxing) ec4d8e43d | 优先借功能地图、独立验证和可恢复的任务交接。verify-atlas 是虚构例子，未带完整驱动。可按需参考 how |
| [Emil Kowalski](https://github.com/emilkowalski/skills/tree/main/skills) · 82d613b20 | ui-research、pick-ui-library、break-ui、interrupt-ui、review-animations、fix-layout-shift、remove-animations、animation-performance | 先检查什么该动，测试重排打断和滚动，必要时去掉动效。可选 animate |
| [Vercel](https://github.com/vercel-labs/agent-skills/tree/main/skills) · 18e8440f8 | react-best-practices、composition-patterns、web-design-guidelines、react-view-transitions | 组件组合、性能和键盘检查，跳过无关服务端规则 |
| [Cloudflare](https://github.com/cloudflare/skills/tree/main/skills) · 632f781b4 | web-perf、agents-sdk、durable-objects、workers-best-practices | 仅在评估边缘运行、状态持久化与性能时参考。现阶段不改变本地数据所有权 |
| [GitHub Copilot 社区目录](https://github.com/github/awesome-copilot/tree/main/skills) · 72b50b3a8 | agentic-eval、agent-architecture、agent-supply-chain | 查多轮评估和第三方能力审查。社区收录并非审核通过 |
| [Google Chrome](https://github.com/GoogleChrome/modern-web-guidance) · [Figma MCP](https://developers.figma.com/docs/figma-mcp-server/) · [Skydive Designer](https://www.skydive.com/templates/designer) | 浏览器指南、画布变量和交互组件、设计任务说明 | 本轮仅验证资料与公开页面，未连接设计账号或写画布 |

## X 线索与长任务方法

- Anthropic 的[多 Agent 研究](https://www.anthropic.com/engineering/multi-agent-research-system)、[长期任务工程](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)与[评测](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)适合一起读。研究任务要保存证据与分歧，接力任务要保存状态与下一步，验收任务要检查实际结果。先做一个有反例的案例再决定是否需要多人分工。
