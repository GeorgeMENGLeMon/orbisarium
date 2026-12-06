# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-06 19:15（CST）**（云端分支 `cloud/20261206-report-polish`）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（按用户授权局部增强 §1.5）** | 1.1–1.4、1.5 前半段及 1.6 均锁定未动；按用户明确要求强化了 **1.5 节 Palantir 与 Orbisarium 护城河壁垒论证**（呼应 1.2 Watson 案例，写清为何随模型迭代受益而非被替代、为何通用聊天 AI 难以轻易取代的三层结构壁垒）。 |
| **第 2 章　需求分析与使用体验** | **已精修（Cloud 首轮完成）** | 保留值班工程师场景（Azure Cobalt 200 / OpenAI / FlashAttention-2）、5 图与 3 表；消除生硬小标题与口语化/元话语；补强图 2-1 至图 2-5 上下文呼应；将 2.3 重塑为面向评阅教师与用户的「本地优先与云服务边界」。 |
| **第 3 章　系统设计（35% 最高权重）** | **已大幅精修（Cloud 首轮完成）** | 保留 3.1–3.6 全部 7 图与 6 表且正文零「见图/如下图」；3.1 重构为「四项架构诉求 → 对应图 3-1 三层协同结构 → React/TS/Vite、Python/FastAPI/Pydantic、SQLite+Source Files 技术栈取舍理由 → 对应图 3-2 三条运行路径」；逐一打通图 3-3（D1/D2 双存储）、图 3-4（V1/V2 换版）、图 3-5（执行前检查）、图 3-6（有界上下文与虚线可选扩展）、图 3-7（双回跳锚点）上下文逻辑。 |
| **第 4 章　核心实现与验证（30%）** | **已精修（Cloud 首轮完成）** | 梳理课程离线版与公开原文版隔离边界（去除不适合读者的内部归档分支表述）；以清晰要点串联 `课程-R01`~`R05` 四项核心代码机制；分层说明调查三段验收法与本地双文摘录基线；整理评阅人 3 步离线复验步骤，保留全部 2026-12-06 实测与缺陷记录。 |
| **第 5 章　用户验收与反馈（5%）** | **已精修（待真实外部试用）** | 去掉生硬防御措辞，清晰呈现两轮独立试用方案、英伟达反例+抽证盲测设计与缺陷分流闭环；表 5-1 严格区分「3 项已完成内部走查改进」与「待开展外部盲测」，未编造任何外部用户反馈。 |
| **第 6 章　成员体会与结项依据** | **待 3 位队友补写个人体会** | 已补齐 6.1 团队总结与 6.2 蒙志侨个人体会；**李思远、李嘉、王博文** 留有明确待补标记（本轮未改第 6 章）。 |
| **附录　关键实现与图像来源** | **已完成（锁定未动）** | 4 段真实核心边界代码节选 + 完整图像来源许可 + 64 条参考资料。 |

## 3. 最近一次云端接力记录（`cloud/20261206-report-polish`）

- **本次修改范围**：精修 `swe-report/Orbisarium团队项目报告.md` 第 2–5 章正文，以及按用户明确授权强化第 1.5 节（Palantir 对照与 Orbisarium 结构护城河段落），并更新 `HANDOFF.md`；**未改动**第 1.1–1.4 节、第 1.6 节、第 6 章、附录、源码或 DOCX/PDF 文件。
- **核心改进点**：
  1. **§1.5 护城河壁垒强化**：呼应 §1.2 Watson 案例，直面“为何不被更强基础模型吞并、为何主流聊天 AI 难以轻易替代”；紧贴图 1-5（Palantir Ontology System 顶部可插拔多模型 + 中层对象/权限承重）与图 1-6（航班处置 vs 研究复核双路径），提炼 Orbisarium 三层结构壁垒——顺应模型迭代的解耦架构、随时间复利的个人研究资产与依据链、确定性的版本/权限/审阅治理边界；
  2. 去除第 2–5 章前版底稿中的机械加粗句首、同质化短句堆砌及内部开发元话语，按第 1 章节奏重写为逻辑自驱的工程叙述；
  3. 逐幅核对第 2–3 章全部 12 幅实图内容（图 2-1 至图 3-7），重写每幅图上下正文使其与图中节点、箭头、虚实线及界面实屏一一对应；
  4. 重点重写第 3.1 节总体架构与技术栈选型，按「需求倒逼架构诉求 → 三层结构分工 → 前后端与存储技术栈取舍理由 → 运行时三条信任路径」展开，并修正 3.1.2 职责域数量（5→6）等细节；
  5. 调整第 2.3 节、第 4.1/4.4 节与第 5 章面向评阅老师与真实读者的叙事口径，同时严守「目标设计 / 已实现 / 自动化实测 / 待独立用户验收」四态区分。
- **本次验证结果**（均已通过）：
  - 第 1.1–1.4 节、第 1.5 节前半段、第 1.6 节、第 6 章及附录与 `main` 字节级一致（0 意外改动）；
  - 全文 20 张图片相对路径 100% 存在、图题与 alt 文本完全匹配，图 1-5、图 1-6 及图 2-1 至图 3-7 上下均有精准承接正文；
  - 15 张表（表 1-1 至表 5-1）编号连续、格式均为 `Table: 表X-Y　标题` 且保持 3 列宽度；
  - 64 条参考资料 `〔1〕`~`〔64〕` 全部引用且定义无缺失、无冗余；
  - 第 2–5 章零「见图 / 如下图 / 上图 / 下图 / 如图所示 / 如下表」，改动段落无中英文间多余空格，Markdown 列表与加粗/行内代码语法平衡。

## 4. 尚未完成的收口动作（回本机后按顺序）

1. **[本机 Mac · 合并云端分支]** 拉取并审阅 `cloud/20261206-report-polish`，确认满意后合并入 `main`：
   ```bash
   git fetch origin
   git diff main..origin/cloud/20261206-report-polish -- swe-report/Orbisarium团队项目报告.md
   git checkout main && git merge --ff-only origin/cloud/20261206-report-polish
   ```
2. **[Cloud 或本机均可]** 如需二轮微调可继续精修；收集并填入 **李思远、李嘉、王博文** 的个人体会（§6.2）与学号。
3. **[仅本机 Mac]** 终稿定版后，重新执行矢量插图与 DOCX 重建（Cloud 未重建 DOCX/PDF）：
   ```bash
   PY=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3
   OUT_VEC=$(mktemp -d) && OUT_DOC=$(mktemp -d)
   $PY -B swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
   $PY -B swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
   ```
4. **[仅本机 Mac · WPS]** 用 WPS 打开最新 `Orbisarium团队项目报告.docx`，补填三位组员学号 → 执行「更新整个目录」（注意本次调整了 2.3、3.1、5.1 二级标题，必须更新目录）→ 导出最终核版 PDF → 逐页检查封面、目录页码、图题同页、表格分页与双面打印效果。
5. **[仅本机 Mac]** 在 `demo/` 中执行一次干净安装与 `npm --prefix webui run build:course` + `course_preview` 实启复验，然后将最终 Word/PDF、`demo/`（不含 `.venv`/`node_modules`/`.runtime`）与简明安装说明整理进 `submission/Orbisarium：主动研究伙伴+蒙志侨/`。
6. **[本机收工后 · 交课后]** 把公开仓 `swe-report/` 里的 DOCX/PDF 替换为脱敏封面并推送至 GitHub 与 Gitee。

## 5. 已验证的测试与环境基线（2026-12-06）

- `demo/tests/test_course_preview.py`（11）+ `demo/tests/test_workbench_reading_loop.py`（7）：**18 passed**
- `app/tests/test_workbench_reading_loop.py`（7）+ `app/tests/test_reading_note_tool.py`（9）+ `app/tests/test_reading_stream_agent.py`（43）+ `app/tests/test_research_application.py`（19）：**78 passed**
- 报告正文 20 张配图全部存在、0 缺失；`生成印刷插图.py` 16/16 SVG 矢量转曲通过；`生成校样.py --team-wps --office-vectors` 生成真实封面 DOCX 通过（本轮更新正文后需在本机重跑以同步 DOCX/PDF）。

## 6. 双仓同步命令速查（本机）

```bash
# 1. 拉取云端更新并合入 main
git fetch origin && git merge --ff-only origin/cloud/20261206-report-polish

# 2. 推送 GitHub main
git push origin main

# 3. 将干净工作树无私史同步到 Gitee main
git checkout gitee-main
git read-tree --reset -u main
git commit -m "sync: update clean workspace from main"
git push gitee gitee-main:main
git checkout main
```
