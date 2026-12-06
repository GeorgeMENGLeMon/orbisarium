# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-07 03:50（CST）**（已统一合入 `main`）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/` 与根目录 `orbi-run`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（§1.1 首段改写为科技新闻领衔）** | 改写 `§1.1` 开篇为模型评测/推理框架领先、财报与算力投入后置；清理 `§1.3` 标点多余空格；同步 `§1.7` 一键运行表述。8 图 + 2 表。 |
| **第 2 章　需求分析与使用体验** | **已完成（逻辑与语气润色完毕）** | 保留值班工程师场景与全部 6 图 + 4 表；修正口语表述与原型定位，正文零加粗。 |
| **第 3 章　系统设计（35% 最高权重）** | **已完成（与 `main` 代码完全一致）** | 共 **13 图 + 8 表**：同步已合入 `main` 的 `EntityGraphViewport` 可拖拽图谱与 `Include exploratory links` 开关、对齐 `§3.5` 与 `§4.4`、统一 FTS5 措辞。 |
| **第 4 章　核心实现与验证（30%）** | **已完成（新增 2 张真实运行实屏）** | 共 **3 图 + 5 表**：保留 `图 4-1` 时序图，新增 `§4.2.3` 嵌入 `图 4-2`（`team-orbi-run-graph.png`，一跳实体图谱与证据回跳）与 `图 4-3`（`team-orbi-run-ion.png`，点击引文高亮 + 分屏 Ion 本地检索）；实测基线更新为 `demo/` 18 passed + `app/` 6 组 91 passed + `./orbi-run --check` 通过。 |
| **第 5 章　用户验收、反馈与全文总结** | **已同步 `§5.4`（待真实外部试用）** | 保留 5.1–5.3 与表 5-1（零编造外部反馈），对齐 **§5.4 全文总结与演进展望**；若截稿前补充 2–3 位同学真实盲测记录可直接填入表 5-1。 |
| **第 6 章　团队分工与体会** | **已完成（团队统一体会）** | **§6.1 表 6-1** 按王博文、蒙志侨、李思远、李嘉排序，成员姓名仅出现在第 1 列；**§6.2 体会**为团队统一体会。 |
| **附录　关键实现与图像来源** | **已完成（标准学术论文 `[1]` 引用）** | 4 段核心边界代码（配 `kate` 浅色高亮卡片）+ 附录 B（已补录 `图 4-2`/`图 4-3` 来源）+ **71 条实证参考资料**（半角 `[1]`~`[71]` 100% 对应引用）。 |

## 3. 最近一次云端合流与验证记录（`main`）

- **全部分支已统一合流至 `main`**：
  1. 已合并 PR #18（`cloud/20261206-reading-graph-composer`，可拖拽实体图谱 `EntityGraphViewport` + 5 个新实体及引文 + 分屏 Ion 聊天 + 更新后的 `demo_webui`）；
  2. 已合并 `cloud/20261206-report-polish`（最新报告、全部 24 幅 SVG 与 28 幅 PNG、升级版 `生成校样.py`、`检查PDF版面.py` 与干净 `README.md`），完整保留 `swe-report/references/` 官方模板与范文；
  3. 已修复 `demo/README.md` 第 16 行过期路径（`cd implementation/orbisarium-reader` → `cd demo`）及第 69 行旧相对链接；
  4. 已在统一 `main` 上运行真实 Headless Chrome (`1440×900`, 2x Retina) 截取 2 张零报错真实运行实屏 `swe-report/design-media/team-orbi-run-graph.png`（`图 4-2`）与 `team-orbi-run-ion.png`（`图 4-3`），嵌入 `§4.2.3` 并写入附录 B；
  5. 已在独立临时虚拟环境中完整复跑统一 `main` 自动化测试：`demo/` **18 passed**、`app/` 核心 6 组（含 `test_agent_runtime.py` 与 `test_reading_graph_entities.py`）**91 passed**、`./orbi-run --check` 一次通过、浏览器控制台与网络 0 报错。

## 4. 仅剩本机 Mac 收口动作（按顺序）

1. **[本机 Mac · 拉取统一 `main`]**
   ```bash
   git fetch origin && git checkout main && git pull --ff-only origin main
   ```
2. **[仅本机 Mac · 生成最新矢量图与 DOCX]**（封面组名 `智能软件研究小组`、四位学号、学术半角上标 `[1]` 与 `kate` 浅色代码卡片均已写入 `生成校样.py`）：
   ```bash
   PY=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3
   OUT_VEC=$(mktemp -d) && OUT_DOC=$(mktemp -d)
   $PY -B swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
   $PY -B swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
   ```
3. **[仅本机 Mac · WPS 核版与双面打印]** 用 WPS 打开新生成的 `Orbisarium团队项目报告.docx` → 核对封面（特别是 `专业班级`、组名与四位学号）→ 右键目录执行 **「更新整个目录」** → 导出 PDF → 运行 `$PY swe-report/build-tools/检查PDF版面.py <PDF路径>` 扫描大空白页与异常页，微调后再导出最终双面打印 PDF（同步替换 `swe-report/Orbisarium团队项目报告.docx` 与 `.pdf`）。
4. **[仅本机 Mac · 组装交付包与同步 Gitee]** 在干净目录验证 `./orbi-run` 与 `demo/`，将最终 Word/PDF、干净可运行代码（剔除 `.venv`/`node_modules`/`.runtime`/`.env.local`）与根目录 `README.md` 整理进 `submission/Orbisarium：主动研究伙伴+蒙志侨/`，核对老师原通知邮箱后发送；同步推至 Gitee `main`。
5. **[本机收工后 · 交课后]** 把公开仓 `swe-report/` 里的 DOCX/PDF 替换为脱敏封面并推送至 GitHub 与 Gitee。

## 5. 已验证的测试与环境基线（2026-12-07 统一 `main`）

- `demo/tests/test_course_preview.py`（11）+ `demo/tests/test_workbench_reading_loop.py`（7）：**18 passed**
- `app/` 核心 6 组 `pytest` 套件（`test_workbench_reading_loop.py`、`test_reading_note_tool.py`、`test_reading_stream_agent.py`、`test_research_application.py`、`test_agent_runtime.py`、`test_reading_graph_entities.py`）：**91 passed**
- `./orbi-run --check`：`OK | ui=reading-stream | items=7 | graphNodes=11 | libraryCandidates=2`；`1440×900` 真实 Chrome 实屏抓取控制台与网络 **0 报错**
- 报告正文 **30 张配图**全部存在、0 缺失（含 **24 幅** `team-*.svg` 可编辑矢量源与对应 PNG + **6 张**真实界面/公开基准实屏）。

## 6. 双仓同步命令速查（本机）

```bash
# 1. 拉取并合并云端分支（见第 4 节第 1 步）
git fetch origin && git checkout main && git pull --ff-only origin main

# 2. 推送 GitHub main
git push origin main

# 3. 将干净工作树无私史同步到 Gitee main
git checkout gitee-main
git read-tree --reset -u main
git commit -m "sync: update clean workspace from main"
git push gitee gitee-main:main
git checkout main
```
