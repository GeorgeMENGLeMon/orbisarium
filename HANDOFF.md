# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 上一阶段：**2026-12-21**（完成 PR #26 主干整合准备，并在 `cloud/20261221-step1-schema-collector-v2` 完成 Step 1：清洁 4 层 SQLite Schema + Collector V2 + 本地私有剪藏 + Stream/Sources 前端契约并进）。

## 2026-12-23 · UI 讨论与建档技能

在 Geo Profiles 712fae5 上补充 [技术索引与两个项目 Skill](Reference/README.md)。先看 [三页设计与后端问题](Reference/Profiles/UI-Study.md)。人物页优先，主页面含侧栏与 Library 其次，暂不设计全图。已有独立设计稿，未批准前端变更。先讨论关注方向、证据、重复事件、反例与短期机会的例子和评测，再决定是否改算法。仅有合成样例及离线校验，未导入、采集、调用模型或更改产品运行时。

## 2026-12-22 · Geo 观察台

基于 Step 1 的 `209cc81`。新增 [Geo 采集与接入说明](docs/GEO.md)，只读个人 Radar 投影、公开源版本快照、岗位历史、研究证据笺与人工判断修订。交互助手更名 Geo，保留旧模型配置 ID。仅交付产品代码，不携带个人数据。

云端已用实际公开源和独立临时库试跑。浏览器通过选择四条材料、保存待审证据笺。后端 57 项和前端 292 项通过，已完成 typecheck、静态构建、demo 自检。真实付费模型未调用，待密钥接入与独立用户验收。跨日连续性和招聘变化仍待积累。

## 1. 当前阶段与里程碑

- **当前主线定位（纯产品开发）**：`main`（`645efcb`）已清理为纯净的 Orbisarium 产品主干（仅保留 `app/`、[Orbisarium.md](Orbisarium.md)、[README.md](README.md)、[AGENTS.md](AGENTS.md)、[HANDOFF.md](HANDOFF.md)、[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) 与跨平台启动入口 `orbi-run*` / `启动 Orbisarium.*`）。
- **Step 0 · 轻量瘦身清障（`chore/slim-dead-packages-20261207` `64b2544`，兜底标签 `pre-slim-20261207`）**：
  - 移除 `app/src/getinfo/` 中 14 个零耦合历史实验死包（58 文件 / 37,613 行）、36 个废弃测试文件及 10 个失效脚本（共精简 79,759 行）；保留 `dossiers`、`harness`、`intelligence`、`investigation`、`paper_atlas`。
- **Step 1（基线）· 真实工作库只读投影 + Observatory 交接包（`feat/real-workspace-reading-stream` `6ea57a0`）**：
  - 新增 [workspace_reading_stream.py](app/src/getinfo/workbench/workspace_reading_stream.py)，实现 **D1 只读投影 + D2 独立旁路存储**：默认以 SQLite `mode=ro` 挂载 `~/.local/share/getinformation/lean-v01/state` 并合并 `app/docs/research/source-atlas/`（100 机读对象 + **11 篇人物/机构深研档案**），所有批注、收藏、书签、关注与手动刷新增量均落盘至 `~/.local/share/orbisarium/overlay/`，原库字节级零修改。
  - **Observatory + Library 交接包（[app/docs/research/observatory/README.md](app/docs/research/observatory/README.md)）**：导入 [handoff-2026-12-02.md](app/docs/research/observatory/handoff-2026-12-02.md)、补齐 [song-han.md](app/docs/research/source-atlas/song-han.md) / [yang-gao.md](app/docs/research/source-atlas/yang-gao.md) 及第一期固定样本 [issue-01-2026-11-23.md](app/docs/research/observatory/issue-01-2026-11-23.md)，并导出脱敏纯公开工作库元数据快照 [local-public-snapshot.json](app/docs/research/observatory/local-public-snapshot.json)（140 实体、70 公开信源、123 公开文章元数据与指纹；零私密正文/SQLite/密钥）。
  - **隐私外发硬拦截**：`privacy_scope="private"` 条目在界面标记「仅本地」，离线检索/阅读/批注可用，但外部模型调用在预算账本前硬返回 HTTP `403`（`private_source_external_blocked`）。
  - **受控手动刷新**：支持在 Library 档案与 Settings 中手动触发公开 RSS / `public-presets.json` 刷新（无后台定时任务），去重后写入旁路 overlay。
- **Step 2 · Observatory + Living Library v1 闭环（`cloud/20261215-observatory-library-v1` `4fa88f2`）**：
  - 实现 4 组确定性验收 Fixture、Living Library Dossier（同名消歧 / 三态渠道 / 可勾选阅读进度持久化）、Observatory 离线建档草案（`humanReviewed=true` 硬门槛）与第一期观察简报视图（5-PR 对照保持 `not_executed`）。
- **Step 2.5 · 文档深度整理与主干整合准备（`cloud/20261221-main-consolidation` `f1a045c`，PR #26 指向 `main`）**：
  - 将整条堆叠链对齐至纯净 `origin/main`（`645efcb`），新增 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) 与 `build:reading-stream` 脚本，归档 73 份历史文档至 [app/docs/archive/](app/docs/archive/README.md)，本地链接与残留均清零。
- **V2 Step 1 · 清洁 4 层 SQLite Schema + Collector V2 + Stream/Sources 前端契约（`cloud/20261221-step1-schema-collector-v2`，基于 `f1a045c`，已提 PR，未自动合并 `main`）**：
  - **已实现**：
    - **清洁 4 层独立 SQLite Schema（WAL + CAS + FTS5）**：新增 [collector_v2/schema.py](app/src/getinfo/collector_v2/schema.py)、[normalize.py](app/src/getinfo/collector_v2/normalize.py) 与 [store.py](app/src/getinfo/collector_v2/store.py)，落盘于独立 `$OVERLAY_ROOT/orbisarium_v2.sqlite` + `$OVERLAY_ROOT/blobs/sha256/...`，完整建表 4 层 13 表 + `documents_fts`（D1 不可变原文/换版/UTF-16 锚点 409 锁/媒体块、Entity & Graph、Kernel 特征快照/Trust/反馈账本、D2 Agent 运行/提案/判断），保持只读旧个人库字节级零修改。
    - **Collector V2 合规适配器与本地私有剪藏**：新增 [adapters/](app/src/getinfo/collector_v2/adapters/__init__.py)（RSS/Atom + 条件请求 `ETag`/`304`、arXiv `v1→v2` 换版、GitHub Releases Atom/JSON、OpenAlex 候选合著边与待审 `proposals`）、[clipper.py](app/src/getinfo/collector_v2/clipper.py)（`/api/ingest/clip` 强制 `privacy_scope="private"`，抽取公开外链与已知实体提及，不绕反爬/不存凭据）、[contracts.py](app/src/getinfo/collector_v2/contracts.py)、[service.py](app/src/getinfo/collector_v2/service.py) 与 [routes.py](app/src/getinfo/collector_v2/routes.py)，并接入 [demo_launcher.py](app/src/getinfo/workbench/demo_launcher.py)（会话 Cookie 作用域同步调整至 `/api` 使 `/api/ingest/clip` 完整继承同源 CSRF 保护）。
    - **前端 Stream / Sources / Clip 契约并进**：新增独立契约客户端 [collectorV2Client.ts](app/webui/src/features/reading-stream/collectorV2Client.ts)、脱敏夹具 [step1StreamSourcesFixture.json](app/webui/src/features/reading-stream/fixtures/step1StreamSourcesFixture.json)、[StreamSourcesView.tsx](app/webui/src/features/reading-stream/StreamSourcesView.tsx)（三态信源矩阵、手动刷新与 `V1→V2` 换版回执、4 轨道筛选、FTS5 检索、boost/mute 反馈计数）与 [LocalClipModal.tsx](app/webui/src/features/reading-stream/LocalClipModal.tsx)，接入 [ReadingStream.tsx](app/webui/src/features/reading-stream/ReadingStream.tsx)（`nav-sources` / `?view=sources`）并重编预编译静态包 `demo_webui/reading-stream.html`。
  - **自动化实测（云端 Linux 沙箱 · 零外网 / 零密钥）**：
    - 后端 9 组 `pytest`（新增 [test_collector_v2.py](app/tests/test_collector_v2.py) 5 项测试 + `test_observatory_library.py`、`test_workspace_reading_stream.py`、`test_agent_runtime.py`、`test_reading_graph_entities.py`、`test_reading_stream_demo.py`、`test_source_atlas.py`、`test_architecture_figures.py`、`test_forecast_reader_handoff.py`）：**94 passed**（78.74s）；
    - 前端 `npm --prefix app/webui run typecheck`：**0 错误**；
    - 前端 `npm --prefix app/webui test`（含新增 [CollectorV2Sources.test.tsx](app/webui/src/features/reading-stream/CollectorV2Sources.test.tsx) 4 项单测）：**36 个测试文件 / 292 项单测全通过**（139.34s）；
    - 前端预编译重编 `npm --prefix app/webui run build:reading-stream`（Vite 3.72s，产物 `reading-stream-Ckxzge7Z.js` / `reading-stream-CWPGG0tn.css`）与 `./orbi-run --demo --check`（**`OK`**）。
  - **待本机真机与真人验收（未在云端执行，严禁标记已完成）**：
    - 在本机 Mac 连接真实个人工作库（`~/.local/share/getinformation/lean-v01/state`）执行 `./orbi-run` 真实浏览器视觉排版、交互手感与暗/亮色主题验收（含新增「信源与剪藏」控制台与本地剪藏抽屉）；
    - 本机真实联网下手动触发 RSS / arXiv / GitHub Releases / OpenAlex 公开拉取与私有 `.env.local` 真实 OpenAI Agents API 端到端联调；
    - 第一期观察简报中建议的「**5 个公开 PR 观察模式对照**」继续保持 **`not_executed`（未执行）**；
    - 下一阶段 Kernel V2（实体级 PPR TrustRank + 负种子阻尼 + 4 轨道正式配额）、Discovery 候选队列与统一 `AgentRunner` Worker 仍属目标设计，待 Step 2/3 分期实现。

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

## 2026-12-22 · Geo 机构与人物档案

基于 Geo 第一版新增个人档案同步、历史版本表、目录检索、双向关系回跳和公开动态。接入方法见 [Geo 文档](docs/GEO.md)。浏览器已验证具名实验室到研究者和企业动态两条路径。后端 58 项与前端 292 项通过，已执行 typecheck、构建和 demo 自检。仍待用户验收。机构和招生覆盖有缺口，目录仅在本机，未写入 Git。
