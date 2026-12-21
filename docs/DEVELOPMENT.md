# Orbisarium 开发者速查指南

本指南面向**直接在本仓库继续开发**的开发者与 Coding Agent，集中列出当前活跃源码地图、运行与打包命令、必跑验证矩阵以及核心架构红线。

- 产品愿景与总规格：[Orbisarium.md](../Orbisarium.md)
- 当前里程碑与验收状态：[HANDOFF.md](../HANDOFF.md)
- 协作规则：[AGENTS.md](../AGENTS.md) · [app/AGENTS.md](../app/AGENTS.md) · [app/webui/AGENTS.md](../app/webui/AGENTS.md)
- 完整文档分层索引：[app/docs/README.md](../app/docs/README.md)（历史归档位于 [app/docs/archive/README.md](../app/docs/archive/README.md)）

---

## 1. 环境初始化（Python 3.12 + Node 22+）

在仓库根目录执行：

```bash
python3 -m venv app/.venv
app/.venv/bin/pip install -e "app[dev]"
npm --prefix app/webui ci
```

> `app/.venv/` 与 `app/webui/node_modules/` 均已加入 `.gitignore`，严禁提交。

---

## 2. 活跃源码地图

### 后端（`app/src/getinfo/workbench/`）

| 模块 | 职责 |
| --- | --- |
| [demo_launcher.py](../app/src/getinfo/workbench/demo_launcher.py) | 统一应用工厂 [`create_workspace_app`] / [`create_demo_app`]、同源会话鉴权、静态包托管与 `--check` 自检入口。 |
| [workspace_reading_stream.py](../app/src/getinfo/workbench/workspace_reading_stream.py) | D1 只读工作库投影（SQLite `mode=ro`）+ D2 旁路 overlay 隔离、Source Atlas 100+ 合并、`privacy_scope="private"` 403 外发拦截与受控手动预设刷新。 |
| [observatory.py](../app/src/getinfo/workbench/observatory.py) | Observatory + Living Library 领域逻辑：11 篇精核档案投影、同名消歧检索、可解释跨对象关系边、渠道三态分离与 URL 规范化、第一期观察简报读模型、离线建档草案模板。 |
| [observatory_routes.py](../app/src/getinfo/workbench/observatory_routes.py) | Observatory API 路由与旁路表（`wb_library_reading_progress`、`wb_observatory_dossiers`、`wb_observatory_channel_meta`）持久化。 |
| [demo_reading_stream.py](../app/src/getinfo/workbench/demo_reading_stream.py) · [reading_library.py](../app/src/getinfo/workbench/reading_library.py) | 7 篇隔离演示阅读流、可重置 RSS 回放与局部实体图谱载荷生成。 |
| [reading_stream_agent.py](../app/src/getinfo/workbench/reading_stream_agent.py) · [agent_runtime.py](../app/src/getinfo/workbench/agent_runtime.py) | 受控工具白名单、失败关闭预算账本、本地确定性双文摘录与可选 `OpenAIAgentsApiRuntime`。 |
| [store.py](../app/src/getinfo/workbench/store.py) | 不可变原文版本库、UTF-16 锚点校验与 HTTP 409 版本锁。 |
| [collector_v2/](../app/src/getinfo/collector_v2/) | Step 1 清洁 4 层独立 SQLite Schema（WAL + CAS 正文块 + FTS5）、RSS/Atom/arXiv/GitHub Releases/OpenAlex 适配器、本地私有剪藏 `/api/ingest/clip` 与 V2 API 路由。 |

### 前端（`app/webui/src/features/reading-stream/`）

| 模块 | 职责 |
| --- | --- |
| [ReadingStream.tsx](../app/webui/src/features/reading-stream/ReadingStream.tsx) | 阅读台主视图、条目列表与「仅本地」隐私标识、侧栏导航（含 Library / 观察简报 / 信源与剪藏入口）与 URL 路由参数（`?view=observatory|sources`）。 |
| [StreamLibrary.tsx](../app/webui/src/features/reading-stream/StreamLibrary.tsx) | Library 实体检索（含别名 / Scholar ID）、`档案列表 / 关系图谱 / 观察简报` 三视图切换与建档入口。 |
| [StreamLibraryProfile.tsx](../app/webui/src/features/reading-stream/StreamLibraryProfile.tsx) | Living Library 深研档案：同名消歧与互跳、来源+核查日机构记录、研究主线、可勾选推荐阅读顺序、历史 Scholar 截面、渠道三态芯片与跨对象关系。 |
| [ObservatoryDraftPanel.tsx](../app/webui/src/features/reading-stream/ObservatoryDraftPanel.tsx) | `+ Observatory 建档`（离线草案 → 消歧/已有档案提示 → 候选渠道勾选 → 人工审阅确认写入 overlay）。 |
| [ObservatoryBriefView.tsx](../app/webui/src/features/reading-stream/ObservatoryBriefView.tsx) | 第一期观察简报视图（E1–E6 去重、三日期拆分、四类证据标签、`not_executed` 5-PR 对照、覆盖盲区）。 |
| [StreamSourcesView.tsx](../app/webui/src/features/reading-stream/StreamSourcesView.tsx) · [LocalClipModal.tsx](../app/webui/src/features/reading-stream/LocalClipModal.tsx) | Collector V2 信源三态矩阵（`verified / unverified / blocked`）、按需手动刷新与 `V1→V2` 换版回执、4 轨道筛选、FTS5 本地检索、boost/mute 反馈计数与本地私有剪藏抽屉。 |
| [EntityGraphCanvas.tsx](../app/webui/src/features/reading-stream/EntityGraphCanvas.tsx) · [EntityGraphViewport.tsx](../app/webui/src/features/reading-stream/EntityGraphViewport.tsx) | 可拖拽实体图谱、探索性/推断边过滤（`supported` vs `inference`）与节点/边检查器。 |
| [client.ts](../app/webui/src/features/reading-stream/client.ts) · [observatoryClient.ts](../app/webui/src/features/reading-stream/observatoryClient.ts) · [collectorV2Client.ts](../app/webui/src/features/reading-stream/collectorV2Client.ts) | 基础 API、Observatory 扩展 API 与 Collector V2 契约客户端（拆分隔离，保护既有单测 Mock）。 |

### 核心研究语料与固定夹具（`app/docs/research/`）

- [app/docs/research/observatory/README.md](../app/docs/research/observatory/README.md)：Observatory 交接包、[issue-01-2026-11-23.md](../app/docs/research/observatory/issue-01-2026-11-23.md) 与脱敏快照 `local-public-snapshot.json`。
- [app/docs/research/source-atlas/README.md](../app/docs/research/source-atlas/README.md)：`catalog.jsonl`（100 机读对象）与 11 篇人物/机构深研档案。

---

## 3. 日常开发、构建与调试

```bash
# 1. 启动后端（本机默认挂接只读个人工作库；无本地库或加 --demo 自动进入隔离演示）
./orbi-run
./orbi-run --demo --no-browser --port 8173

# 2. 前端热更新开发（代理 /api 到 8173）
WORKBENCH_API_URL=http://127.0.0.1:8173 npm --prefix app/webui run dev

# 3. 修改 app/webui 后重编预编译阅读台静态包（更新 app/src/getinfo/workbench/demo_webui/）
npm --prefix app/webui run build:reading-stream
```

---

## 4. 提交前必跑验证矩阵

| 维度 | 命令 | 覆盖范围 |
| --- | --- | --- |
| 后端核心测试 | `app/.venv/bin/python -m pytest -v app/tests/test_collector_v2.py app/tests/test_observatory_library.py app/tests/test_workspace_reading_stream.py app/tests/test_agent_runtime.py app/tests/test_reading_graph_entities.py app/tests/test_reading_stream_demo.py` | 清洁 4 层 V2 Schema + Collector V2 + 剪藏、4 组 Observatory 夹具、D1 只读隔离、403 隐私拦截、409 版本锁、Agent 预算账本与图谱契约 |
| 文档与图源检查 | `app/.venv/bin/python app/scripts/sync_reference_book.py --check && app/.venv/bin/python -m pytest -v app/tests/test_architecture_figures.py app/tests/test_source_atlas.py` | 参考书派生视图同步、架构图源一致性、`app/README.md` 与 Source Atlas 本地断链 |
| 前端类型检查 | `npm --prefix app/webui run typecheck` | 全量 TypeScript 静态检查 |
| 前端单测 | `npm --prefix app/webui test` | 全量 Vitest（含 `StreamLibrary`、`ReadingStream`、`EntityGraphCanvas`、`ObservatoryLibrary`、`CollectorV2Sources` 等） |
| 静态包重编 | `npm --prefix app/webui run build:reading-stream` | 清理旧哈希并生成最新 `app/src/getinfo/workbench/demo_webui/reading-stream.html` 及 `assets/` |
| 启动器自检 | `./orbi-run --demo --check`（本机有真实库时另跑 `./orbi-run --check`） | 端到端启动、静态包托管与核心 API 冒烟 |

---

## 5. 关键架构与回归红线

1. **只读原库字节级不动**：绝不向 `source_root` 写入数据或变更其 SQLite 文件；新持久化一律落在独立 `overlay_root` 的新表或增量表中。
2. **四类状态严格分离**：文档、PR 描述和界面文案始终区分「目标设计 / 已实现 / 自动化实测 / 待独立用户验收」，不编造实测结果，不将 `not_executed` 标为已执行。
3. **无后台定时 & 无静默订阅**：不启用后台轮询定时器，不自动订阅未审核候选渠道；建档提交必须经过 `humanReviewed=true`。
4. **前端回归契约**：保持 `StreamLibrary.test.tsx` 的焦点顺序、英文无障碍地标（`Close Library`、`Add`、`Channels`、`Indexed activity`、`Relationship graph`）与“禁用 `follow`/`subscribe` 按钮文案”断言；新扩展接口放在 `observatoryClient.ts`。
5. **仓库与远端纪律**：严禁提交 `.env*`、`*.sqlite`、`auth.json`、`artifacts/`、`.runtime/`、`.venv/`、`node_modules/`；仅推送 GitHub `origin`，云端任务开独立 `cloud/YYYYMMDD-*` 分支提 PR，绝不自动合并或强推 `main`。
