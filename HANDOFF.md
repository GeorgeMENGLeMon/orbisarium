# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-07 04:30（CST）**（已统一合入 `main` 并完成云端视觉基线加固）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/` 与根目录 `orbi-run`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（§1.1 精修完毕）** | `§1.1` 首段融合「今天刷屏的是Skills，明天焦点变成了Harness，后天又换成Loop」热词轮动，第二段改为「2026年11月英伟达的股价波动」。8 图 + 2 表。 |
| **第 2 章　需求分析与使用体验** | **基线已更新（待 6 Pro 增补 4–5 张配图）** | `图2-3`/`图2-4` 已替换为最新 `orbi-run` 阅读台与分屏 Ion 实屏（且修复 `IonWorkspace.css` 长标题溢出 Bug）；`§2.1.1`–`§2.3` 长文字段将交由 ChatGPT 6 Pro 增补概念/结构图并审图。 |
| **第 3 章　系统设计（35% 最高权重）** | **基线已就绪（待 6 Pro 补小节配图）** | 已有 13 图 + 8 表；已预置真实 `team-frontend-uix-settings.png`（含实时 Kernel 五维打分、UC-07 409 演示与 ToolHarness 账本）供 `§3.1.1` 直接嵌入，`§3.1.2`/`§3.3.3`/`§3.6` 交 6 Pro 补图。 |
| **第 4 章　核心实现与验证（30%）** | **已完成（3 图 + 5 表，待补性能柱状图）** | `图4-2`/`图4-3` 已加细框线；前端 `ReadingRecall`/`StreamSettings`/`EntityGraphCanvas` 70 tests 通过 + `./orbi-run --check` 通过。 |
| **第 5 章　用户验收、反馈与全文总结** | **待 6 Pro 补验收流程图（零编造反馈）** | 保留 5.1–5.4 与表 5-1；若截稿前补充 2–3 位同学真实盲测记录可直接填入表 5-1。 |
| **第 6 章　团队分工与体会** | **已完成（无需配图）** | **§6.1 表 6-1** 按王博文、蒙志侨、李思远、李嘉排序；**§6.2 体会**为团队统一体会。 |
| **附录　关键实现与图像来源** | **已完成（71/71 标准 `[1]` 引用，零蓝链）** | 4 段核心边界代码（修复 Snippet #4 超宽换行）+ 附录 B（去除唯一蓝色外链，改为 `[41]`）+ 71 条参考资料。 |

## 3. 最近一次云端合流与视觉基线加固记录（`main`）

- **全部分支统一合流 + 云端实机排雷**：
  1. 已修复 PR #18 引入的真实 UI Bug：`app/webui/src/features/reading-stream/IonWorkspace.css` 为 `.ion-workspace` 补齐 `grid-template-columns: minmax(0, 1fr)` 并为 `.ion-header` 补齐 `min-width: 0`，彻底解决长文章标题（如 Azure Cobalt 200）将右侧「研究工具 / 放大 / 关闭」与「保存草稿 / 本地原文摘录」挤出屏幕的问题；重新编译 `app/src/getinfo/workbench/demo_webui/`，前端 Vitest **70 passed**、`tsc --noEmit` 0 错、`./orbi-run --check` 0 错；
  2. 已使用修复后的最新 `orbi-run`（`1440×900` 2x Retina，控制台 0 报错）重截并细框装裱 `图2-3`（`team-latest-reader-source.png`）、`图2-4`（`team-latest-reader-context.png`，含完整顶栏按钮与展开的「已核对 2 个版本」回执）、`图4-2`/`图4-3`，并新增实屏 `swe-report/design-media/team-frontend-uix-settings.png` 供 `§3.1.1` 嵌入；同步修正 `§2.4` 日期（`2026-11-18`）与节名（`Benchmark highlights over Cobalt 100`）；
  3. 已在云端实际编译 DOCX→PDF 并逐页检查，在 `swe-report/build-tools/生成校样.py` 中根治 4 处真实版式暗坑：封面全部 13 行左右边缘像素级对齐、按学校模板强制全部一级章新开一页、恢复 Pandoc 全部 `•` 与 `1. 2. 3.` 列表编号并防止长路径拉伸中文、跨平台统一 `22pt` 行距；在 `生成印刷插图.py` 中兼容 Linux 无头 Chrome。

## 4. 仅剩交接动作（ChatGPT 6 Pro 增图/终审 → 我们二次 Review → 最终提交）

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
