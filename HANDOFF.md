# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-07 03:35（CST）**（云端分支 `cloud/20261206-report-polish`）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/` 与根目录 `orbi-run`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（§1.1 首段改写为科技新闻领衔）** | 改写 `§1.1` 开篇为模型评测/推理框架领先、财报与算力投入后置（去掉 `央行` 与生硬过渡）；清理 `§1.3` 标点多余空格；同步 `§1.7` 一键运行表述。8 图 + 2 表。 |
| **第 2 章　需求分析与使用体验** | **已完成（逻辑与语气润色完毕）** | 保留值班工程师场景与全部 6 图 + 4 表；修正 `§2.2` 口语表述（`用嘴回复`→`以纯文本回复`）与 `§2.4` 评价措辞（`落后版本形态`→`原型形态`），正文零加粗。 |
| **第 3 章　系统设计（35% 最高权重）** | **已完成（跨章一致性已对齐）** | 共 **13 图 + 8 表**：消除 `§3.5` 与 `§4.4` 关于外部运行时核验的状态滞后，统一 `§3.2`/`§3.2.3` 的 FTS5 表述，平滑 `§3.2.4` 图谱演进措辞并消除多处 `顺着`/`需要XX的是` 机械重复。 |
| **第 4 章　核心实现与验证（30%）** | **已同步 `6f22141` 与 `orbi-run` 实测** | 1 图 + 5 表；同步 `§4.1`、`表 4-1`（补列 `agent_runtime.py`/`agent_tools.py`/`kernel_scoring.py` 与零 Node.js 启动入口）及 `§4.2.1`（V1/V2 换版防污染与五维热冷原型）。 |
| **第 5 章　用户验收、反馈与全文总结** | **已同步 `§5.4` 总结（待真实外部试用）** | 保留 5.1–5.3 与表 5-1（零编造外部反馈），对齐 **§5.4 全文总结与演进展望**与第 4 章实测基线。 |
| **第 6 章　团队分工与体会** | **已完成（团队统一体会）** | **§6.1 表 6-1** 按王博文、蒙志侨、李思远、李嘉排序，成员姓名仅出现在第 1 列；**§6.2 体会**为团队统一体会。 |
| **附录　关键实现与图像来源** | **已完成（标准学术论文 `[1]` 引用）** | 4 段核心边界代码（配 `kate` 浅色高亮卡片）+ 附录 B（统一 `[64]` 上标）+ **71 条实证参考资料**（半角 `[1]`~`[71]` 全部正文引用无悬空）。 |

## 3. 最近一次云端接力记录（`cloud/20261206-report-polish`）

- **最新一轮（12-07 凌晨 · 全文逻辑润色 + 封面学号组名补全 + 学术论文 `[1]` 引用规范化）**：
  1. 重写 `§1.1` 首段为科技新闻开篇（实验室新模型评测 + 开源社区推理框架在先，科技公司财报与算力投入在后，去掉 `央行` 及生硬的“等到真正想弄清…”）；
  2. 完成全篇 1–6 章逻辑与行文审查，修正跨章滞后（`§1.7`、`§3.5`、`§4.1`/`表 4-1`、`§4.2.1`、`§5.4` 与 `main` `6f22141` 及 `orbi-run` 实测完全一致），统一 `§3.2`/`§3.2.3` FTS5 措辞，消除口语词（`用嘴回复`、`落后版本形态`）、标点多余空格与多处 `顺着`/`需要XX的是` 重复过渡；
  3. 补全 `swe-report/build-tools/生成校样.py` 封面字段（保持原有封面顺序 **蒙志侨 → 李思远 → 李嘉 → 王博文** 不变）：组名 **`智能软件研究小组`**、蒙志侨 `U202312140`、李思远 `U202410035`、李嘉 `U202414631`、王博文 `U202414609`，默认日期更新为 `2026年12月7日`；
  4. 按标准学术论文格式（GB/T 7714 / IEEE，确认学校模板无特殊要求）将正文中宽全角 `〔1〕` 全面切换为紧凑半角 `Times New Roman` 上标 **`[1]`**（黑色无下划线、保留 PDF 内部点击跳转），并将 71 条 `参考资料` 升级为 `[1] ...` 10.5pt 悬挂缩进统一排布（修复旧版超链接文字未套用字号与颜色的问题）。
- **代码 / Demo / 报告一致性核对备忘（回本机处理）**：
  1. `demo/README.md` 第 18 行仍留有旧路径 `cd implementation/orbisarium-reader`（应改为 `cd demo`）；
  2. `origin/main` 与 PR #18（`cloud/20261206-reading-graph-composer`，OPEN）中的 `orbi-run` 局部图谱 `EntityGraphCanvas.tsx` 默认 `showExploratory`/`exploratory = true`（便于演示展示橙色虚线假设边，可勾选关闭），而主工程统一阅读界面 `GraphModal.tsx` 默认隐藏假设边；PR #18 图谱与分屏 Ion 按钮仍有少量英文文案，合并前可按需微调；
  3. 封面 `专业班级` 当前为 `数据科学2401班、2402班`，因蒙志侨学号为 `U202312140`，导出前请在 WPS 核对班级字段是否准确。

## 4. 尚未完成的收口动作（回本机后按顺序）

1. **[本机 Mac · 合并代码与云端报告分支]** 先审阅/合并 PR #18（如需，并顺手将 `demo/README.md` L18 改为 `cd demo`），再将 `cloud/20261206-report-polish` 合入 `main`（以云端分支的报告、排版脚本、`README.md` 与 `HANDOFF.md` 为准）：
   ```bash
   git fetch origin
   git checkout main && git pull --ff-only origin main
   git merge --no-commit origin/cloud/20261206-report-polish || true
   git checkout origin/cloud/20261206-report-polish -- \
     swe-report/Orbisarium团队项目报告.md \
     swe-report/build-tools/生成校样.py \
     swe-report/build-tools/检查PDF版面.py \
     README.md HANDOFF.md
   git add swe-report/Orbisarium团队项目报告.md swe-report/build-tools/ README.md HANDOFF.md
   git commit -m "merge: integrate polished report, cover IDs, paper [1] citations, and clean README into main"
   ```
2. **[仅本机 Mac]** 终稿定版后，重新执行矢量插图与 DOCX 重建（`生成印刷插图.py` 将自动处理全部 **24 幅** `team-*.svg` 转曲；封面组名与四位学号已写入 `生成校样.py`）：
   ```bash
   PY=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3
   OUT_VEC=$(mktemp -d) && OUT_DOC=$(mktemp -d)
   $PY -B swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
   $PY -B swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
   ```
3. **[仅本机 Mac · WPS]** 用 WPS 打开最新 `Orbisarium团队项目报告.docx`，核对封面（特别是 `专业班级`、组名与四位学号）→ 右键目录执行 **「更新整个目录」**（防止空目录！）→ 导出核版 PDF → 运行 `$PY swe-report/build-tools/检查PDF版面.py <PDF路径>` 3 秒扫描大空白页与异常页，微调后再导出最终双面打印 PDF。
4. **[仅本机 Mac]** 在干净环境中复验启动入口（`orbi-run` 与 `demo/`），将最终 Word/PDF、可运行系统代码（不含 `.venv`/`node_modules`/`.runtime`/`.env.local`）与简明安装说明整理进 `submission/Orbisarium：主动研究伙伴+蒙志侨/`。
5. **[本机收工后 · 交课后]** 把公开仓 `swe-report/` 里的 DOCX/PDF 替换为脱敏封面并推送至 GitHub 与 Gitee。

## 5. 已验证的测试与环境基线（2026-12-06）

- `demo/tests/test_course_preview.py`（11）+ `demo/tests/test_workbench_reading_loop.py`（7）：**18 passed**
- `app/` 阅读流与运行时 5 组 `pytest` 套件（含最新 `orbi-run` / `OpenAIAgentsApiRuntime` 闭环，`main` 提交 `779c13c`）：**87 passed**；`1440×900` 浏览器端到端验收 `http://127.0.0.1:5262/` 控制台与网络 0 报错
- 报告正文 **28 张配图**全部存在、0 缺失（含 **24 幅** `team-*.svg` 可编辑矢量源与对应 PNG）；回本机合入 `main` 后执行 `生成印刷插图.py`、`生成校样.py` 与 WPS 最终导出。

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
