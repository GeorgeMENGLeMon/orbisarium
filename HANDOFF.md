# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-15**（导入 Observatory 完整交接包、补齐韩松/高阳档案与脱敏公开工作库快照，就绪转入 Cloud 开发）。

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
  - **待独立日常试用验收**：真实日常多日连续阅读、跨文判断修订工作流与大资料库长期增量刷新效果尚未完成多日真人验收。

## 2. 当前产品工程基线（`app/`）

- **默认启动模式（`./orbi-run`）**：检测到 `~/.local/share/getinformation/lean-v01/state/data/runtime.sqlite` 时默认进入**真实个人工作库只读投影模式**（`--demo` 切回 7 篇隔离样例演示；干净机器自动回退演示模式）。
- **前端（`app/webui/`）**：React 19 + TypeScript + Vite，预编译阅读流（`app/src/getinfo/workbench/demo_webui/reading-stream.html`）已同步支持按需正文加载、大列表筛选与「仅本地」隐私徽章、Library 100+ Source Atlas 候选检索与深研笔记直达、Settings 工作区状态与手动刷新入口。
- **后端（`app/src/getinfo/`）**：FastAPI + SQLite 三轴存储模型、同源会话鉴权中间件、只读原库投影 + 旁路 overlay 隔离、UTF-16 版本绑定批注（过期 409 拦截）、双文幂等摘录（`modelUsed=false`）、Kernel 五维评分、一跳局部实体关系图、受控工具白名单与失败关闭单行预算账本、可选可插拔 `OpenAIAgentsApiRuntime`。
- **一键自检入口**：`./orbi-run --check`（校验真实个人工作库只读投影且使用临时旁路，零副作用）；`./orbi-run --demo --check`（校验 7 篇隔离演示模式）。

## 3. 下一阶段产品研发重点（候选项）

1. **真实个人工作库日常试用与跨文判断修订闭环（D1/D2）**：在真实多源案例上打通“保存开放问题 → 手动刷新新材料到达对照旧问题 → 受控 Ion 核查反例 → 人工审阅修订研究笺并保留旧判断依据链”。
2. **局部关系图与实体档案深化**：完善多渠道身份归并、`source-atlas` 精核对象的可接入性核验（将 `auto_capture: unverified` 逐批实测升级）、可审核的 `Candidate` / `Hypothesis` 边流转。
3. **检索与大语料性能演进**：基于日常增长后的语料规模（160 → 1,000+ 篇）评估 SQLite FTS5 与增量索引性能。

## 4. 常用开发命令

```bash
# 启动个人工作台（默认真实工作库只读投影；加 --demo 切回 7 篇演示）
./orbi-run
./orbi-run --check
./orbi-run --demo --check

# 运行主工程核心后端测试
cd app && PYTHONPATH=src:.:.venv/lib/python3.12/site-packages /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 -m pytest \
  tests/test_workspace_reading_stream.py tests/test_agent_runtime.py tests/test_reading_graph_entities.py

# 前端构建与测试（修改 app/webui 后需同步更新预编译 reading-stream.html）
npm --prefix app/webui run typecheck
npm --prefix app/webui test
```
