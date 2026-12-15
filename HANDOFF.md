# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-15**（完成 Observatory + Living Library v1 闭环 PR #24，并在 `cloud/20261215-docs-optimization` 完成全仓文档深度整理、历史归档归类与开发手册补齐）。

## 1. 当前阶段与里程碑

- **已完成（冻结归档）**：华中科技大学《软件工程》（2026）课程项目交付已全部完成。
  - GitHub 冻结交课标签：**`swe-2026-submission`**（基于终版 `5e4b3be`，公开报告封面学号已脱敏）；
  - Gitee 课程归档仓（`hust-software-engineering-2026`）：已同步冻结于 **`be0991c`**（0 密钥、封面脱敏，评阅期保持不动）；
  - 本机未脱敏完整个人原档：保存于 `~/Resources/hust-software-engineering/final-submission-2026/`。
- **Step 0（轻量瘦身清障，分支 `chore/slim-dead-packages-20261207`，兜底标签 `pre-slim-20261207`）**：
  - 清理 GitHub `origin` 上 6 条已 100% 合入 `main` 的课程期 `cloud/20261206-*` / `20261207-*` 远程分支；
  - 移除 `app/src/getinfo/` 中 14 个零耦合历史实验死包（58 文件 / 37,613 行）、36 个废弃测试文件及 10 个失效脚本（共精简 79,759 行）；保留 `dossiers`、`harness`、`intelligence`、`investigation`、`paper_atlas`。
- **Step 1 + Observatory Cloud 交接准备（分支 `feat/real-workspace-reading-stream`）**：
  - 新增 [workspace_reading_stream.py](app/src/getinfo/workbench/workspace_reading_stream.py)，实现 **D1 只读投影 + D2 独立旁路存储**：默认以 SQLite `mode=ro` 挂载 `~/.local/share/getinformation/lean-v01/state`（151 篇真实归档：123 公开 + 28 仅本地私有）并合并 `app/docs/research/source-atlas/`（100 机读对象 + **11 篇人物/机构深研档案**），所有批注、收藏、书签、关注与手动刷新增量均落盘至 `~/.local/share/orbisarium/overlay/`，原库字节级零修改。
  - **Observatory + Library Cloud 交接包（[app/docs/research/observatory/README.md](app/docs/research/observatory/README.md)）**：
    - 完整导入 [handoff-2026-12-02.md](app/docs/research/observatory/handoff-2026-12-02.md)（2026-08-04 至 2026-12-02 共 11 轮 Observatory 研究与 5 项开发验收方向）；
    - 补齐 [song-han.md](app/docs/research/source-atlas/song-han.md)、[yang-gao.md](app/docs/research/source-atlas/yang-gao.md) 及独立样本 [issue-01-2026-11-23.md](app/docs/research/observatory/issue-01-2026-11-23.md)；
    - 导出脱敏纯公开工作库元数据快照 [local-public-snapshot.json](app/docs/research/observatory/local-public-snapshot.json)（140 实体、70 公开信源、10 条 `event_entities`、123 条公开文章元数据与指纹；严格排除全部 28 条 `private` 恢复记录、第三方全文正文、SQLite 二进制与任何密钥/本机路径），供 Cloud 无本机数据库即可推进 Observatory + Library 研发。
  - **隐私外发硬拦截**：`privacy_scope="private"` 条目在界面标记「仅本地」，离线检索/阅读/批注可用，但外部 OpenAI API 调用在预算账本前硬返回 HTTP `403`（`private_source_external_blocked`）。
  - **受控手动刷新**：支持在 Library 档案与 Settings 中手动触发公开 RSS / `public-presets.json` 刷新（无后台定时任务），去重后写入旁路 overlay。
- **Step 2 · Observatory + Living Library v1 闭环（分支 `cloud/20261215-observatory-library-v1`，PR #24，基于 `feat/real-workspace-reading-stream` `6ea57a0`，未合并 `main`）**：
  - **已实现**：
    - **后端领域模型与旁路 API**：新增 [observatory.py](app/src/getinfo/workbench/observatory.py) 与 [observatory_routes.py](app/src/getinfo/workbench/observatory_routes.py)，接入 [workspace_reading_stream.py](app/src/getinfo/workbench/workspace_reading_stream.py)、[reading_library.py](app/src/getinfo/workbench/reading_library.py) 与 [demo_reading_stream.py](app/src/getinfo/workbench/demo_reading_stream.py)。完整实现 4 项核心语义：同名消歧（`Shunyu Yao` 独立返回姚顺宇 `alfredyao` 与姚顺雨 `ysymyth`）、可解释跨对象关系（`thematic_contrast` 标为 `inference` 非合作、`talk_host` 禁止标成共同作者、`homonym_distinction`、`official_source`、`source_lineage`，每条边携带出处与核查日）、渠道三态分离（`sourceRole` / `captureStatus` / `verificationStatus` + 旧域名/双斜杠 URL 去重规范化，覆盖 Gabriel Wu、Yann LeCun 离 X 迁移与 Google Scholar 限流不填假引用数），以及第一期观察简报结构化读模型（E1–E6 去重、`eventDate`/`photoCapturedDate`/`publishedDate`/`verifiedDate` 拆分、Decider v2 不继承 v1 降本数据、四类主张证据标签、覆盖盲区，并将“5 个公开 PR 观察模式对照”显式锁定为 `not_executed`「未执行」）。
    - **旁路 Overlay 持久化与只读隔离**：新增 `wb_library_reading_progress`、`wb_observatory_dossiers`、`wb_observatory_channel_meta` 三张旁路表，不修改 D1 只读原库或既有 `wb_stream_library_*` 表结构；支持 `/observatory/drafts` 离线确定性建档草案（`modelUsed=false`，默认未勾选任何候选渠道）与 `/observatory/drafts/commit` 人工审阅确认硬门槛（未勾选 `humanReviewed=true` 返回 HTTP `422`）。
    - **前端 Living Library Dossier + Observatory UI**：升级 [StreamLibraryProfile.tsx](app/webui/src/features/reading-stream/StreamLibraryProfile.tsx)、[StreamLibrary.tsx](app/webui/src/features/reading-stream/StreamLibrary.tsx)、[EntityGraphCanvas.tsx](app/webui/src/features/reading-stream/EntityGraphCanvas.tsx) 与 [ReadingStream.tsx](app/webui/src/features/reading-stream/ReadingStream.tsx)，新增 [observatoryClient.ts](app/webui/src/features/reading-stream/observatoryClient.ts)、[ObservatoryDraftPanel.tsx](app/webui/src/features/reading-stream/ObservatoryDraftPanel.tsx) 与 [ObservatoryBriefView.tsx](app/webui/src/features/reading-stream/ObservatoryBriefView.tsx)，并重编 [demo_webui/reading-stream.html](app/src/getinfo/workbench/demo_webui/reading-stream.html) 及对应静态产物。
  - **自动化实测（云端 Linux 沙箱，零外网、零密钥）**：
    - 后端 `pytest`（[test_observatory_library.py](app/tests/test_observatory_library.py) 含 4 组确定性验收 Fixture + 工作区/Demo 集成、以及 `test_workspace_reading_stream.py`、`test_agent_runtime.py`、`test_reading_graph_entities.py`、`test_reading_stream_demo.py`）：**45 passed**（零失败）；
    - 前端 `npm --prefix app/webui run typecheck`：**0 错误**；
    - 前端 `npm --prefix app/webui test`（含新增 [ObservatoryLibrary.test.tsx](app/webui/src/features/reading-stream/ObservatoryLibrary.test.tsx) 6 项单测与既有 282 项单测）：**35 个测试文件 / 288 项单测全部通过**；
    - 启动器自检 `./orbi-run --demo --check`：**OK**（`items=7 | graphNodes=29 | libraryCandidates=13`）；
    - 临时夹具工作库 `create_workspace_app` 冒烟验证：**OK**（验证重编前端静态资源、114 个 Library 对象 / 110 份档案、32 节点关系图及 5 类可解释关系、`Shunyu Yao` 双人物消歧、6 事件简报与 `not_executed` 标记，且 `source_root/data/runtime.sqlite` SHA-256 字节级不变）。
  - **待本机真机与真人验收（未在云端执行，严禁标记已完成）**：
    - 在本机 Mac 连接真实个人工作库（`~/.local/share/getinformation/lean-v01/state`）执行 `./orbi-run` 真实浏览器视觉排版、交互手感与暗/亮色主题验收；
    - 连接本机私有 `.env.local` 做真实 OpenAI Agents API 端到端联调（验证 `privacy_scope="private"` 真机 HTTP `403` 拦截与公开文章跨文引用）；
    - 第一期观察简报中建议的「**5 个公开 PR 观察模式对照**」明确保持 **`not_executed`（未执行）**，留待后续独立复现实验；
    - 真实日常多日连续阅读、跨文判断修订工作流与大资料库长期增量刷新效果尚未完成多日真人验收。
- **Step 2.5 · 文档深度整理与历史归档归类（分支 `cloud/20261215-docs-optimization`，基于 `cloud/20261215-observatory-library-v1`）**：
  - 重写并统一根 [README.md](README.md)、[app/README.md](app/README.md)、[app/webui/README.md](app/webui/README.md) 与三层 `AGENTS.md`（[AGENTS.md](AGENTS.md)、[app/AGENTS.md](app/AGENTS.md)、[app/webui/AGENTS.md](app/webui/AGENTS.md)）；
  - 新增一页式开发手册 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)、文档分层导航 [app/docs/README.md](app/docs/README.md) 与前端一键静态打包命令 `npm --prefix app/webui run build:reading-stream`（[build-reading-stream.mjs](app/webui/scripts/build-reading-stream.mjs)）；
  - 修复 [Orbisarium.md](Orbisarium.md) 中 156 处 `app/` 迁移路径与 3 处已退役原型链接（本地断链归零）；修复 `app/README.md` 断链使 `test_source_atlas.py` 全通过；
  - 通过 `git mv` 将 28 份过期 Azure/VPS 运维文档、5 份 Make 提示词、14 份 2026 Plans/Specs、3 份 Goals 与旧版静态 UI 预览目录统一归档至 [app/docs/archive/](app/docs/archive/README.md)，并保留全部受代码、测试及受保护参考书引用的路径。

## 2. 当前产品工程基线（`app/`）

- **默认启动模式（`./orbi-run`）**：检测到 `~/.local/share/getinformation/lean-v01/state/data/runtime.sqlite` 时默认进入**真实个人工作库只读投影模式**（`--demo` 切回 7 篇隔离样例演示；干净机器自动回退演示模式）。
- **前端（`app/webui/`）**：React 19 + TypeScript + Vite，预编译阅读流（`app/src/getinfo/workbench/demo_webui/reading-stream.html`）已同步支持按需正文加载、大列表筛选与「仅本地」隐私徽章、Library 100+ Source Atlas 候选检索与深研档案（含消歧提示、可勾选阅读顺序、三态渠道矩阵、可解释跨对象关系）、Observatory 建档草案（Draft → 人工审阅 → 写入 Overlay）与第一期观察简报视图、Settings 工作区状态与手动刷新入口。
- **后端（`app/src/getinfo/`）**：FastAPI + SQLite 三轴存储模型、同源会话鉴权中间件、只读原库投影 + 旁路 overlay 隔离、UTF-16 版本绑定批注（过期 409 拦截）、双文幂等摘录（`modelUsed=false`）、Kernel 五维评分、一跳局部实体关系图（含 `supported` / `inference` 区分与关系出处）、Observatory 档案与简报 API、受控工具白名单与失败关闭单行预算账本、可选可插拔 `OpenAIAgentsApiRuntime`。
- **一键自检入口**：`./orbi-run --check`（校验真实个人工作库只读投影且使用临时旁路，零副作用）；`./orbi-run --demo --check`（校验 7 篇隔离演示模式）。

## 3. 下一阶段产品研发重点（候选项）

1. **真实个人工作库日常试用与跨文判断修订闭环（D1/D2）**：在本机 Mac 上验证 Observatory + Living Library 视觉与交互，并打通“保存开放问题 → 手动刷新新材料到达对照旧问题 → 受控 Ion 核查反例 → 人工审阅修订研究笺并保留旧判断依据链”。
2. **局部关系图与实体档案深化**：将 `source-atlas` 精核对象的候选渠道从 `unverified` 逐批实测升级（保持三状态独立展示），按真实研究窗口生成第 2 期观察简报并执行可复现的 5-PR 对照实验。
3. **检索与大语料性能演进**：基于日常增长后的语料规模（160 → 1,000+ 篇）评估 SQLite FTS5 与增量索引性能。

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
