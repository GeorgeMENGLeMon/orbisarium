# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-21**（`cloud/20261221-main-consolidation` 完成整条 `slim + real-workspace + Observatory/Library v1 + docs-optimization` 堆叠链与 `origin/main` `645efcb` 的纯净产品主干对齐，准备合回 `main`）。

## 1. 当前阶段与里程碑

- **当前主线定位（纯产品开发）**：`main`（`645efcb`）已清理为纯净的 Orbisarium 产品主干（仅保留 `app/`、[Orbisarium.md](Orbisarium.md)、[README.md](README.md)、[AGENTS.md](AGENTS.md)、[HANDOFF.md](HANDOFF.md)、[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) 与跨平台启动入口 `orbi-run*` / `启动 Orbisarium.*`）。
- **Step 0 · 轻量瘦身清障（`chore/slim-dead-packages-20261207` `64b2544`，兜底标签 `pre-slim-20261207`）**：
  - 移除 `app/src/getinfo/` 中 14 个零耦合历史实验死包（58 文件 / 37,613 行）、36 个废弃测试文件及 10 个失效脚本（共精简 79,759 行）；保留 `dossiers`、`harness`、`intelligence`、`investigation`、`paper_atlas`。
- **Step 1 · 真实工作库只读投影 + Observatory 交接包（`feat/real-workspace-reading-stream` `6ea57a0`）**：
  - 新增 [workspace_reading_stream.py](app/src/getinfo/workbench/workspace_reading_stream.py)，实现 **D1 只读投影 + D2 独立旁路存储**：默认以 SQLite `mode=ro` 挂载 `~/.local/share/getinformation/lean-v01/state` 并合并 `app/docs/research/source-atlas/`（100 机读对象 + **11 篇人物/机构深研档案**），所有批注、收藏、书签、关注与手动刷新增量均落盘至 `~/.local/share/orbisarium/overlay/`，原库字节级零修改。
  - **Observatory + Library 交接包（[app/docs/research/observatory/README.md](app/docs/research/observatory/README.md)）**：导入 [handoff-2026-12-02.md](app/docs/research/observatory/handoff-2026-12-02.md)、补齐 [song-han.md](app/docs/research/source-atlas/song-han.md) / [yang-gao.md](app/docs/research/source-atlas/yang-gao.md) 及第一期固定样本 [issue-01-2026-11-23.md](app/docs/research/observatory/issue-01-2026-11-23.md)，并导出脱敏纯公开工作库元数据快照 [local-public-snapshot.json](app/docs/research/observatory/local-public-snapshot.json)（140 实体、70 公开信源、123 公开文章元数据与指纹；零私密正文/SQLite/密钥）。
  - **隐私外发硬拦截**：`privacy_scope="private"` 条目在界面标记「仅本地」，离线检索/阅读/批注可用，但外部模型调用在预算账本前硬返回 HTTP `403`（`private_source_external_blocked`）。
  - **受控手动刷新**：支持在 Library 档案与 Settings 中手动触发公开 RSS / `public-presets.json` 刷新（无后台定时任务），去重后写入旁路 overlay。
- **Step 2 · Observatory + Living Library v1 闭环（`cloud/20261215-observatory-library-v1` `4fa88f2`）**：
  - **已实现**：
    - 后端领域模型与旁路 API（[observatory.py](app/src/getinfo/workbench/observatory.py)、[observatory_routes.py](app/src/getinfo/workbench/observatory_routes.py)）：同名消歧（`Shunyu Yao` 独立返回姚顺宇 `alfredyao` 与姚顺雨 `ysymyth`）、可解释跨对象关系（`thematic_contrast` 标为 `inference` 非合作、`talk_host` 禁止标成共同作者、`homonym_distinction`、`official_source`、`source_lineage`）、渠道三态分离（`sourceRole` / `captureStatus` / `verificationStatus` + URL 规范化去重）、第一期观察简报读模型（E1–E6 去重、三日期拆分、Decider v2 不继承 v1 指标、四类证据标签、覆盖盲区，并将“5 个公开 PR 观察模式对照”锁定为 `not_executed`「未执行」）。
    - 旁路 Overlay 表（`wb_library_reading_progress`、`wb_observatory_dossiers`、`wb_observatory_channel_meta`）：支持离线建档草案（`modelUsed=false`，默认未勾选候选渠道）与人工审阅确认硬门槛（未勾选 `humanReviewed=true` 返回 HTTP `422`）。
    - 前端 Living Library Dossier + Observatory UI（[StreamLibraryProfile.tsx](app/webui/src/features/reading-stream/StreamLibraryProfile.tsx)、[ObservatoryDraftPanel.tsx](app/webui/src/features/reading-stream/ObservatoryDraftPanel.tsx)、[ObservatoryBriefView.tsx](app/webui/src/features/reading-stream/ObservatoryBriefView.tsx)、[EntityGraphCanvas.tsx](app/webui/src/features/reading-stream/EntityGraphCanvas.tsx)）与预编译静态包 [demo_webui/reading-stream.html](app/src/getinfo/workbench/demo_webui/reading-stream.html)。
- **Step 2.5 · 文档深度整理与历史归档归类（`cloud/20261215-docs-optimization` `db2e46f`）**：
  - 重写并统一根 [README.md](README.md)、[app/README.md](app/README.md)、[app/webui/README.md](app/webui/README.md) 与三层 `AGENTS.md`；新增一页式开发手册 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)、文档分层导航 [app/docs/README.md](app/docs/README.md) 与一键打包脚本 `npm --prefix app/webui run build:reading-stream`（[build-reading-stream.mjs](app/webui/scripts/build-reading-stream.mjs)）；修复 [Orbisarium.md](Orbisarium.md) 全部本地迁移断链；通过 `git mv` 将 73 份历史运维/Make 提示词/2026 Plans & Specs/Goals/旧静态预览归档至 [app/docs/archive/](app/docs/archive/README.md)。
- **主干整合准备（`cloud/20261221-main-consolidation`，指向 `main` 的合并 PR，未自动合并 `main`）**：
  - **已实现**：将上述完整堆叠链与 `origin/main`（`645efcb`）对齐合并，严格保持纯净产品主干口径（清除已移除的根目录旧捆绑资源与非产品口径残留），保留 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) 与最新产品能力。
  - **自动化实测（云端 Linux 沙箱，零外网、零密钥，本分支实跑）**：
    - 后端核心 + 文档/图源 `pytest`（`test_observatory_library.py`、`test_workspace_reading_stream.py`、`test_agent_runtime.py`、`test_reading_graph_entities.py`、`test_reading_stream_demo.py`、`test_source_atlas.py`、`test_architecture_figures.py`）+ `sync_reference_book.py --check`：**56 passed**（41.78s，参考书派生视图 `in sync`）；
    - 前端 `npm --prefix app/webui run typecheck`（**0 错误**）、`npm --prefix app/webui test`（**35 个测试文件 / 288 项单测全通过**）与 `npm --prefix app/webui run build:reading-stream`（**Vite 2.06s 通过**）；
    - 启动器自检 `./orbi-run --demo --check`（**`OK`**，`items=7 | graphNodes=29 | libraryCandidates=13`）、18 份核心/索引文档本地链接审计（**0 断链**）、11 份现行文档残留扫描（**0 残留**）与 1,373 追踪文件禁传项扫描（**0 禁传**）。
  - **待本机真机与真人验收（未在云端执行，严禁标记已完成）**：
    - 在本机 Mac 连接真实个人工作库（`~/.local/share/getinformation/lean-v01/state`）执行 `./orbi-run` 真实浏览器视觉排版、交互手感与暗/亮色主题验收；
    - 连接本机私有 `.env.local` 做真实 OpenAI Agents API 端到端联调（验证 `privacy_scope="private"` 真机 HTTP `403` 拦截与公开文章跨文引用）；
    - 第一期观察简报中建议的「**5 个公开 PR 观察模式对照**」明确保持 **`not_executed`（未执行）**，留待后续独立复现实验；
    - 真实日常多日连续阅读、跨文判断修订工作流与大资料库长期增量刷新效果尚未完成多日真人验收。

## 2. 当前产品工程基线（`app/`）

- **默认启动模式（`./orbi-run`）**：检测到 `~/.local/share/getinformation/lean-v01/state/data/runtime.sqlite` 时默认进入**真实个人工作库只读投影模式**（`--demo` 切回 7 篇隔离样例演示；干净机器自动回退演示模式）。
- **前端（`app/webui/`）**：React 19 + TypeScript + Vite，预编译阅读流（`app/src/getinfo/workbench/demo_webui/reading-stream.html`）已同步支持按需正文加载、大列表筛选与「仅本地」隐私徽章、Library 100+ Source Atlas 候选检索与深研档案（含消歧提示、可勾选阅读顺序、三态渠道矩阵、可解释跨对象关系）、Observatory 建档草案（Draft → 人工审阅 → 写入 Overlay）与第一期观察简报视图、Settings 工作区状态与手动刷新入口。
- **后端（`app/src/getinfo/`）**：FastAPI + SQLite 三轴存储模型、同源会话鉴权中间件、只读原库投影 + 旁路 overlay 隔离、UTF-16 版本绑定批注（过期 409 拦截）、双文幂等摘录（`modelUsed=false`）、Kernel 五维评分、一跳局部实体关系图（含 `supported` / `inference` 区分与关系出处）、Observatory 档案与简报 API、受控工具白名单与失败关闭单行预算账本、可选可插拔 `OpenAIAgentsApiRuntime`。
- **一键自检入口**：`./orbi-run --check`（校验真实个人工作库只读投影且使用临时旁路，零副作用）；`./orbi-run --demo --check`（校验 7 篇隔离演示模式）。

## 3. 下一阶段产品研发重点（目标设计 · 待分期排期实现）

1. **清洁 4 层 SQLite Schema（独立 V2 / Overlay DB）+ Collector V2**：
   - D1 不可变原文层（`documents`、`document_versions`、`passage_anchors`、`media_blobs` + 内容寻址 + FTS5）、Entity & Graph 层（`entities`、`entity_channels`、`entity_edges`）、Kernel 特征与反馈层（`feature_snapshots`、`entity_trust`、`user_interactions`）、D2 研究与 Agent 运行层（`agent_runs`、`proposals`、`judgments`）；
   - Collector V2 三条合规通道：确定性脚本底座（RSS/Atom + arXiv + GitHub Releases + OpenAlex/Semantic Scholar）、本地隐私剪藏接口 `/api/ingest/clip`（`privacy_scope="private"`，不绕反爬/不存凭据）、按需 Agent Web Research。
2. **Kernel V2（实体级 TrustRank + 4 轨道防空洞打分）与 Library 个人图谱拓展**：
   - 以人工确认关注的实体为种子运行 Personalized TrustRank（支持负种子阻尼），内容按「信任圈一手动态 / 突发与跨源事件 / Learning Course 深度教程 / 探索与反例槽（15%–20%）」四轨道分流；同步记录 `feature_snapshots` 与 `user_interactions`（攒够 300+ 真实反馈后再评估轻量本地 Reranker）；
   - Discovery 候选队列（可解释推荐理由 → 人工 Follow 晋级种子）。
3. **统一 Agent Worker 调度与前端契约并进**：
   - 统一 `AgentRunner` + SQLite 任务队列（确定性 Python 控权限/隐私/预算，Agent 仅产出结构化 `Proposal`），每个垂直切片先锁定 Pydantic + TypeScript + Fixture JSON Contract 实现视觉与后端并行推进。

## 4. 常用开发命令

完整开发手册与验证矩阵见 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)。

```bash
# 启动个人工作台（默认真实工作库只读投影；加 --demo 切回 7 篇演示）
./orbi-run
./orbi-run --check
./orbi-run --demo --check

# 运行主工程核心后端与文档测试
app/.venv/bin/python -m pytest -v \
  app/tests/test_observatory_library.py app/tests/test_workspace_reading_stream.py \
  app/tests/test_agent_runtime.py app/tests/test_reading_graph_entities.py \
  app/tests/test_reading_stream_demo.py app/tests/test_architecture_figures.py \
  app/tests/test_source_atlas.py

# 前端校验、测试与预编译阅读台静态包
npm --prefix app/webui run typecheck
npm --prefix app/webui test
npm --prefix app/webui run build:reading-stream
```
