# `app/docs/` 文档索引

本目录按「**现行活跃研发文档** / **受保护项目参考书** / **历史归档**」三层组织。日常研发与 Agent 接手请先读根目录 [AGENTS.md](../../AGENTS.md)、[HANDOFF.md](../../HANDOFF.md) 与 [开发速查指南](../../docs/DEVELOPMENT.md)，不要默认注入历史归档全文。

## 1. 现行活跃文档（日常开发直接参考）

| 目录 / 文件 | 职责 |
| --- | --- |
| [research/observatory/README.md](research/observatory/README.md) | Observatory + Living Library 研发交接包、第一期观察简报参考样本（[issue-01-2026-11-23.md](research/observatory/issue-01-2026-11-23.md)）与脱敏公开元数据快照。 |
| [research/source-atlas/README.md](research/source-atlas/README.md) | 100+ 机读追踪对象（`catalog.jsonl`）与 11 篇人物/机构深研档案（含韩松、高阳、两位 Shunyu Yao 等）。 |
| [research/README.md](research/README.md) | 个人研究所、知识积累、研究 Agent 与阅读体验的 6 个方法论专题库。 |
| [architecture/reading-architecture.md](architecture/reading-architecture.md) | 当前阅读与证据架构、4 张可编辑架构图与变更影响检查表（受 `test_architecture_figures.py` 校验）。 |
| [architecture/integrated-reading-v0.1.md](architecture/integrated-reading-v0.1.md) | 阅读流、局部图谱、Library 与受控 Ion 交互契约。 |
| [architecture/figma-visual-source-of-truth.md](architecture/figma-visual-source-of-truth.md) | WebUI 视觉基线与版式约束。 |
| [architecture/research-intelligence-model-v0.1.md](architecture/research-intelligence-model-v0.1.md) | 领域模型契约（与 [contracts/ui-read-model-v0.1.md](contracts/ui-read-model-v0.1.md) 配套）。 |
| [operations/README.md](operations/README.md) | 仍生效的自动化登记表（`automation-registry.md`）、公开预设策略（`public-preset-discovery.md`）及代码依赖的运行时说明。 |
| [decisions/](decisions/) | 架构决策记录（ADR）。 |

## 2. 受保护项目参考书与派生视图（请勿手工破坏受保护原文）

| 文件 | 说明 |
| --- | --- |
| [context/getinformation-chat-handoff.md](context/getinformation-chat-handoff.md) | 历史总书（包含受 `app/tests/test_reference_book.py` 校验的受保护愿景、需求与架构原文）；**最新工程进度以根 [HANDOFF.md](../../HANDOFF.md) 为准**。 |
| [context/current-progress.md](context/current-progress.md) · [context/getinformation-system-map.md](context/getinformation-system-map.md) | 由 `app/scripts/sync_reference_book.py` 从总书派生的快照视图，请勿手工直接编辑。 |
| [context/getinformation-source-index.md](context/getinformation-source-index.md) | 总书章节与专题检查点索引。 |
| [context/ui-grounded-fixtures/](context/ui-grounded-fixtures/) | 前后端自动化测试使用的结构化 UI 夹具（保留原路径供 17+ 项测试读取）。 |

## 3. 历史归档（非现行规范，按需检索）

- [archive/README.md](archive/README.md)：已归档的早期 Azure/VPS 运维方案、Figma Make 提示词、2026 年中 Plans/Specs、Goals 与旧静态 UI 预览页面。
- [history/getinformation-attempts-and-lessons.md](history/getinformation-attempts-and-lessons.md)：早期探索尝试与教训记录（历史参考，非当前开发指令）。
