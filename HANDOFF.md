# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-07 03:08（CST）**（云端分支 `cloud/20261206-report-polish`）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（已优化 §1.1 首段，去正文加粗）** | 按明确要求改写 `§1.1` 开篇去掉唐突的“备课老师”；保留 1.1 后段–1.4、1.5 护城河壁垒、1.6 计划与 **§1.7 NABCD（表 1-2）+ 可行性分析**。8 图 + 2 表。 |
| **第 2 章　需求分析与使用体验** | **已完成（含 UML 用例图与对象局部图衔接）** | 保留值班工程师场景与全部 5 图并嵌入 **图 2-6**（`team-uml-usecase`），补齐 `§2.4` 对象档案与一跳局部图衔接，正文零加粗。6 图 + 4 表。 |
| **第 3 章　系统设计（35% 最高权重）** | **已完成（含 UML、对象四视角与 Kernel 热冷分层）** | 共 **13 图 + 8 表**：同步 `§3.2.4`（区分 `GraphModal` 静态黄金角与 `EntityGraphViewport` 可拖拽画布）与 `§3.3.2`（如实注明 `kernel_scoring.py` 五维分层原型已在 `orbi-run` 落地，冷归档/自动 Reheat/贝叶斯校准为目标架构）。 |
| **第 4 章　核心实现与验证（30%）** | **已同步 `orbi-run` 闭环实测与一键启动** | 1 图 + 5 表；回本机合入 PR #18（`cloud/20261206-reading-graph-composer`）后可顺手截 2–3 张新版可拖拽图谱/分屏 Ion 实屏补入第 4 章。 |
| **第 5 章　用户验收、反馈与全文总结** | **结构已对齐模板（待真实外部试用）** | 保留 5.1–5.3 与表 5-1（零编造外部反馈），以及 **§5.4 全文总结与演进展望**。 |
| **第 6 章　团队分工与体会** | **已完成（团队统一体会）** | **§6.1 表 6-1** 按王博文、蒙志侨、李思远、李嘉排序，已删「兼项目统筹」，成员姓名仅出现在第 1 列；**§6.2 体会**改为团队统一体会。 |
| **附录　关键实现与图像来源** | **已完成（代码已折行适配 A4 卡片）** | 4 段真实核心边界代码（单行 ≤ 74 字符，配 `kate` 浅色高亮卡片）+ 附录 B + **71 条实证参考资料**（`〔1〕`~`〔71〕`）。 |

## 3. 最近一次云端接力记录（`cloud/20261206-report-polish`）

- **最新一轮（12-07 凌晨 · 正文去加粗 + §1.1/README 清理 + 排版引擎升级）**：
  1. 优化 `§1.1` 第一段，去掉唐突的“备课老师/学生”表述；
  2. 清理全篇正文、列表与表格内的全部 **150 处 `**...**` 加粗**（符合正文宋体小四不加粗规范），并把附录 A 超长 Python 代码行优雅折行至 ≤ 74 字符；
  3. 同步 `§3.2.4`（`GraphModal` vs `EntityGraphViewport`）与 `§3.3.2`（`kernel_scoring.py` 原型已落点）；
  4. 同步 `origin/main` 最新 `README.md` 并删去方式一标题中的「推荐评阅老师使用」；
  5. 升级 `swe-report/build-tools/生成校样.py`（封面顺序不变）：新增 Pandoc `--highlight-style=kate` 内联颜色浅灰左蓝条代码卡片、正文强制去加粗兜底、列表与 71 条参考文献精排、3 列表智能列宽 + 密集长表浅灰细横线、以及图片 `9.6cm` 防半页空白上限；新增本地免费预检脚本 `swe-report/build-tools/检查PDF版面.py`。
- **外部 PR #18（`cloud/20261206-reading-graph-composer`，OPEN）审查提醒**：可拖拽实体图谱与分屏 Ion 聊天已完成且通过 282 前端 + 161 后端 + 18 Demo 测试，但图谱按钮与输入框占位符仍有较多英文且 `exploratory` 默认设为 `true`（与报告“默认隐藏假设边”略有出入），合并前可按需微调。

## 4. 尚未完成的收口动作（回本机后按顺序）

1. **[本机 Mac · 合并代码与云端报告分支]** 先审阅/合并 PR #18（如需），再将 `cloud/20261206-report-polish` 合入 `main`（以云端分支的报告、排版脚本、`README.md` 与 `HANDOFF.md` 为准）：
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
   git commit -m "merge: integrate polished report, print builder upgrades, and clean README into main"
   ```
2. **[仅本机 Mac]** 终稿定版后，重新执行矢量插图与 DOCX 重建（`生成印刷插图.py` 将自动处理全部 **24 幅** `team-*.svg` 转曲）：
   ```bash
   PY=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3
   OUT_VEC=$(mktemp -d) && OUT_DOC=$(mktemp -d)
   $PY -B swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
   $PY -B swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
   ```
3. **[仅本机 Mac · WPS]** 用 WPS 打开最新 `Orbisarium团队项目报告.docx`，补填三位组员学号 → 右键目录执行 **「更新整个目录」**（防止空目录！）→ 导出核版 PDF → 运行 `$PY swe-report/build-tools/检查PDF版面.py <PDF路径>` 3 秒扫描大空白页与异常页，微调后再导出最终双面打印 PDF。
4. **[仅本机 Mac]** 复验启动入口（`orbi-run` 与 `demo/`），将最终 Word/PDF、可运行系统代码（不含 `.venv`/`node_modules`/`.runtime`）与简明安装说明整理进 `submission/Orbisarium：主动研究伙伴+蒙志侨/`。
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
