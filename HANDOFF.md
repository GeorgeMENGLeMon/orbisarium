# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新于2026年12月7日。本轮审校基于 `main@5650483`，源文件与修复在独立审阅分支。

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/` 与根目录 `orbi-run`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（§1.1 精修完毕）** | `§1.1` 首段融合「今天刷屏的是Skills，明天焦点变成了Harness，后天又换成Loop」热词轮动，第二段改为「2026年11月英伟达的股价波动」。8 图 + 2 表。 |
| 第 2 章　需求分析与使用体验 | 11 图、4 表 | 增补单点追问、独立来源、机会候选、权限和本地/云端路径。原阅读与分屏实屏保留，现为图2-8、2-9。 |
| 第 3 章　系统设计 | 18 图、8 表 | 设置实屏为图3-3。会话校验、前缀结构、预算预占与边缘检索分别配图；区分启发式评分与统计校准、应用文本前缀与推理服务物理缓存。 |
| 第 4 章　核心实现与验证 | 6 图、5 表 | 两条启动路径、调查验收和原Mac小样本各有独立插图。原一跳图谱与分屏Ion实屏为图4-3、4-4。 |
| 第 5 章　用户验收与反馈 | 1 图、1 表 | 图5-1为两轮独立试用与撤证流程；等待独立参与者验收。 |
| **第 6 章　团队分工与体会** | **已完成（无需配图）** | **§6.1 表 6-1** 按王博文、蒙志侨、李思远、李嘉排序；**§6.2 体会**为团队统一体会。 |
| **附录　关键实现与图像来源** | **已完成（71/71 标准 `[1]` 引用，零蓝链）** | 4 段核心边界代码（修复 Snippet #4 超宽换行）+ 附录 B（去除唯一蓝色外链，改为 `[41]`）+ 71 条参考资料。 |

## 3. 最近一次云端合流与视觉基线加固记录（`main`）

- **全部分支统一合流 + 云端实机排雷**：
  1. 已修复 PR #18 引入的真实 UI Bug：`app/webui/src/features/reading-stream/IonWorkspace.css` 为 `.ion-workspace` 补齐 `grid-template-columns: minmax(0, 1fr)` 并为 `.ion-header` 补齐 `min-width: 0`，彻底解决长文章标题（如 Azure Cobalt 200）将右侧「研究工具 / 放大 / 关闭」与「保存草稿 / 本地原文摘录」挤出屏幕的问题；重新编译 `app/src/getinfo/workbench/demo_webui/`，前端 Vitest **70 passed**、`tsc --noEmit` 0 错、`./orbi-run --check` 0 错；
  2. 已使用修复后的最新 `orbi-run`（`1440×900` 2x Retina，控制台 0 报错）重截并细框装裱 `图2-3`（`team-latest-reader-source.png`）、`图2-4`（`team-latest-reader-context.png`，含完整顶栏按钮与展开的「已核对 2 个版本」回执）、`图4-2`/`图4-3`，并新增实屏 `swe-report/design-media/team-frontend-uix-settings.png` 供 `§3.1.1` 嵌入；同步修正 `§2.4` 日期（`2026-11-18`）与节名（`Benchmark highlights over Cobalt 100`）；
  3. 已在云端实际编译 DOCX→PDF 并逐页检查，在 `swe-report/build-tools/生成校样.py` 中根治 4 处真实版式暗坑：封面全部 13 行左右边缘像素级对齐、按学校模板强制全部一级章新开一页、恢复 Pandoc 全部 `•` 与 `1. 2. 3.` 列表编号并防止长路径拉伸中文、跨平台统一 `22pt` 行距；在 `生成印刷插图.py` 中兼容 Linux 无头 Chrome。

## 4. 本轮审阅与交课

本轮在 `cloud/20261207-architecture-print-review` 整理了报告 Markdown、13 组自制 SVG/PNG、两组修订的历史图、构建脚本和软件修复。UTF-16、受控付费调查、最高可用端口与跨平台 CA 路径有相应回归。12月6日历史记录和本轮12月7日复验按样本范围分别记载。Word封面与表6-1各自保留基线顺序。在Linux从仓库根目录重建本轮审版时使用：

```bash
python swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --outdir proof --preview-pdf
python swe-report/build-tools/检查PDF版面.py proof/Orbisarium团队项目报告.pdf
```

以下步骤用于回到学校WPS环境核版、双面打印与交课。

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

## 5. 修订前的测试与环境基线（`main@5650483`）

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
