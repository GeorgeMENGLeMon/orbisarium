# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新于 2026-12-06。

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（锁定不动）** | 1.1–1.6，8 图（图 1-1 至 1-8）+ 表 1-1（32 项任务）。 |
| **第 2 章　需求分析与使用体验** | **已补强（初轮完成）** | 保留 2.1–2.5 值班工程师场景与 5 图；新增 **2.6 需求模型**（表 2-2 核心用例 `UC-01`~`UC-08` + 表 2-3 `课程-R01`~`R08` 需求追踪矩阵）。可按需在 Cloud 做行文微调。 |
| **第 3 章　系统设计（35% 最高权重）** | **已大幅补强（初轮完成）** | 保留 3.1–3.6 全部 7 图及承接正文；新增 **3.1.2 核心模块职责表（表 3-1）**、**3.2.2 SQLite 核心表字典与 ER 关系（表 3-3）**、**3.3.1 四段确定性核心算法与状态机**、**3.4.1 安全边界/失败关闭预算账本与异常降级表（表 3-4）**、**3.5.1 核心 HTTP 接口契约清单（表 3-6）**。全部核对自 `app/` 与 `demo/` 真实源码。 |
| **第 4 章　核心实现与验证（30%）** | **已补强（初轮完成）** | 新增代码目录映射（表 4-1）、四项关键机制实现说明、2026-12-06 实跑自动化测试汇总（表 4-3：`demo` 18/18、`app` 核心 78/78 全部通过）、四项真实缺陷修复记录（表 4-4）及离线 `demo/` 评阅安装步骤。 |
| **第 5 章　用户验收与反馈（5%）** | **已结构化（待真实外部试用）** | 保留 5.1–5.2 独立试用与反例盲测方案；新增表 5-1 区分「已完成本机内部走查及 3 项改进」与「待开展外部盲测」。严禁编造反馈；若交课前有同学实测可直接补充真实记录。 |
| **第 6 章　成员体会与结项依据** | **待 3 位队友补写个人体会** | 已补齐 6.1 团队总结与 6.2 蒙志侨个人体会；**李思远、李嘉、王博文** 留有明确待补标记。 |
| **附录　关键实现与图像来源** | **已完成** | 补齐 4 段真实核心边界代码节选（同事务版本锁、UTF-16 批注核验、双文幂等摘录、课程隔离中间件）+ 完整图像来源许可 + 64 条参考资料。 |

## 3. 尚未完成的收口动作（按顺序）

1. **[Cloud 或本机均可]** 通读第 2–6 章，按个人口吻细调措辞；收集并填入 **李思远、李嘉、王博文** 的个人体会（§6.2）与学号。
2. **[仅本机 Mac]** 若正文有新增修改，重新执行矢量插图与 DOCX 重建：
   ```bash
   PY=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3
   OUT_VEC=$(mktemp -d) && OUT_DOC=$(mktemp -d)
   $PY -B swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
   $PY -B swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
   ```
3. **[仅本机 Mac · WPS]** 用 WPS 打开最新 `Orbisarium团队项目报告.docx`，补填三位组员学号 → 执行「更新整个目录」→ 导出最终核版 PDF → 逐页检查封面、目录页码、图题同页、表格分页与双面打印效果。
4. **[仅本机 Mac]** 在 `demo/` 中执行一次干净安装与 `npm --prefix webui run build:course` + `course_preview` 实启复验，然后将最终 Word/PDF、`demo/`（不含 `.venv`/`node_modules`/`.runtime`）与简明安装说明整理进 `submission/Orbisarium：主动研究伙伴+蒙志侨/`。
5. **[本机收工后 · 交课后]** 把公开仓 `swe-report/` 里的 DOCX/PDF 替换为脱敏封面并推送。

## 4. 已验证的测试与环境基线（2026-12-06）

阅读台交互更新在 `cloud/20261206-reading-graph-composer`。从仓库根目录运行 `./orbi-run`，在 Library → 关系图谱拖动节点，点击实体后的引文可跳回保存版本。阅读文章时打开 Ion 可以拖动分隔线，输入框支持 `@` 提及资料、`/` 选择操作。详细范围记录在[当前能力](app/docs/context/current-progress.md#current-state)。

- `demo/tests/test_course_preview.py`（11）+ `demo/tests/test_workbench_reading_loop.py`（7）：**18 passed**
- `app/tests/test_agent_runtime.py`（6）+ `app/tests/test_workbench_reading_loop.py`（7）+ `app/tests/test_reading_note_tool.py`（9）+ `app/tests/test_reading_stream_agent.py`（43）+ `app/tests/test_research_application.py`（19）：**84 passed**
- **单命令工作台 + 可插拔 OpenAI Agents API 骨架已实测跑通**：
  - 核心模块：`app/src/getinfo/workbench/agent_runtime.py`（`AgentRuntime`、`LocalExcerptRuntime`、`OpenAIAgentsApiRuntime`、`verify_citations`、`InvestigationService`）、`investigation_routes.py`、`demo_ui.html`、`app/scripts/run_orbisarium_demo.py`。
  - 无 Key 默认离线运行 `LocalExcerptRuntime`（`modelUsed=false`）；配置受限权限 `.env.local`（绝不入库）后可显式勾选外发至 OpenAI Agents API（`OpenAI-Beta: agents=v1`，`environment={"type":"none"}`）。
  - **真实联调验收（2026-12-06 21:09）**：通过本机代理 `127.0.0.1:7892` 调用保存的 `Research Evidence Verifier`（`agent_6b155abf9a3c81919034802ebefa502f`，`gpt-6.2-sol`）核查 Azure Cobalt 200 + OpenAI 值班案例：HTTP 201 完成、**5/5 条本地引文全部通过 `CitationVerifier` 逐字核验（0 幻觉）**、远端会话自动删除（`remoteSessionDeleted=true`）、草稿落盘 SQLite、消耗 `15,447 input (14,461 cached) / 1,694 output`。
- 报告正文 20 张配图全部存在、0 缺失；`生成印刷插图.py` 16/16 SVG 矢量转曲通过；`生成校样.py --team-wps --office-vectors` 生成真实封面 DOCX 通过。

## 5. 双仓同步命令速查（本机）

```bash
# 1. 拉取云端更新（若通勤时在 Cloud 改过）
git fetch origin && git pull --rebase origin main

# 2. 推送 GitHub main
git push origin main

# 3. 将干净工作树无私史同步到 Gitee main
git checkout gitee-main
git read-tree --reset -u main
git commit -m "sync: update clean workspace from main"
git push gitee gitee-main:main
git checkout main
```
