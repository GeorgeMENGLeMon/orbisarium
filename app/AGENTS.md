# Orbisarium App Engineering Rules（`app/`）

本文件是根目录 [AGENTS.md](../AGENTS.md) 在 `app/` 工程目录内的实施细则。阅读前请先确认根 [HANDOFF.md](../HANDOFF.md) 与 [docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md)；涉及前端界面时同时读取 [webui/AGENTS.md](webui/AGENTS.md)。

## 1. 运行边界与存储不变量

- **D1 只读原库 / D2 旁路 Overlay 硬隔离**：`workspace_reading_stream.py` 以 SQLite `mode=ro` 挂载个人工作库，所有交互状态、批注、阅读进度、建档档案与手动刷新增量一律落盘至独立 `overlay_root`，并经由 `assert_safe_overlay_root` 校验禁止指向源库或受保护个人目录。
- **隐私外发硬拦截**：`privacy_scope="private"` 条目支持本地检索、阅读与批注，但任何外部模型调用必须在预算账本前硬返回 HTTP `403`（`private_source_external_blocked`）。
- **版本锁与锚点不可静默漂移**：批注与阅读位置绑定精确 `versionId` 与 UTF-16 锚点；过期版本写入返回 HTTP `409`。
- **受控运行时与零后台定时**：Agent 是可替换研究运行时而非数据所有者；确定性 Python 负责鉴权、预算账本、来源校验与写入闸门。不引入任意 shell/SQL 工具，不启用后台定时器；任何周期性任务必须先核查 [docs/operations/automation-registry.md](docs/operations/automation-registry.md)。

## 2. Observatory 与 Living Library 语义红线

- **同名消歧**：同名人物（如 `Shunyu Yao` 的姚顺宇 `alfredyao` 与姚顺雨 `ysymyth`）必须独立建档、独立绑定主页/CV/机构与论文列表，严禁混并。
- **可解释关系边**：严格区分 `supported`（有直接公开依据）与 `inference`（研究推断 / 主题对照，如 `thematic_contrast`）；`talk_host` 严禁标注为共同作者；每条边须保留 `relationType`、出处 URL 与核查日期。
- **来源渠道三态分离**：独立维护 `sourceRole`（来源角色）、`captureStatus`（`unverified` / `rss_verified` / `rate_limited` / `manual_only`）与 `verificationStatus`（`verified_identity` / `unverified` / `snapshot_only`）；限流源（如 Google Scholar）不得伪造引用数；未审核渠道绝不静默订阅。
- **人工审阅门槛**：`/observatory/drafts` 生成离线确定性待审草案（`modelUsed=false`，候选渠道默认 `selected=false`）；`/observatory/drafts/commit` 必须校验 `humanReviewed=true`，否则返回 HTTP `422`。
- **观察简报日期与反例口径**：区分 `eventDate` / `photoCapturedDate` / `publishedDate` / `verifiedDate`；新版本不自动继承旧版降本数据；区分 `vendor_claim` / `independent_user` / `prior_counterexample` / `unverified`；未实跑实验（如第 1 期 5-PR 对照）必须显式标注 `not_executed`。

## 3. 文档与图源保护红线

- **活跃文档 vs 历史归档**：现行文档索引见 [docs/README.md](docs/README.md)。[docs/archive/](docs/archive/) 与 [docs/history/getinformation-attempts-and-lessons.md](docs/history/getinformation-attempts-and-lessons.md) 均为历史非规范材料，**不得**默认注入 Agent 上下文，也**不得**按历史计划自动启动任务或部署云资源。
- **受保护历史参考书**：[docs/context/getinformation-chat-handoff.md](docs/context/getinformation-chat-handoff.md) 包含受 `tests/test_reference_book.py` 校验的受保护愿景、需求与架构原文；请勿修改受保护片段。若确需更新总书快照段落，改后必须运行 `python app/scripts/sync_reference_book.py` 并通过 `--check` 校验。日常工程最新进度统一维护在根 [HANDOFF.md](../HANDOFF.md)。
- **架构图与视觉基线**：修改阅读/证据架构图源前先查 [docs/architecture/reading-architecture.md](docs/architecture/reading-architecture.md) 与 [../docs/visual-authoring/SKILL.md](../docs/visual-authoring/SKILL.md)，改动后运行 `pytest app/tests/test_architecture_figures.py`；WebUI 视觉基线参考 [docs/architecture/figma-visual-source-of-truth.md](docs/architecture/figma-visual-source-of-truth.md)。

## 4. 安全与验证

- 严禁提交 `.env*`、`auth.json`、私钥、`*.sqlite`、`artifacts/`、`.runtime/`、`.venv/`、`node_modules/`。
- 优先使用零外网、零密钥的确定性夹具测试；涉及 `workbench/` 或 `observatory` 的改动提交前至少运行：
  - `pytest app/tests/test_observatory_library.py app/tests/test_workspace_reading_stream.py app/tests/test_agent_runtime.py app/tests/test_reading_graph_entities.py app/tests/test_reading_stream_demo.py`
  - `./orbi-run --demo --check`（改动启动器或前端静态包时必跑）
- 涉及 `docs/research/` 或 `app/README.md` 链接改动时，额外运行 `pytest app/tests/test_source_atlas.py`。
