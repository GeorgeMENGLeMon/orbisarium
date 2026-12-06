# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-06 21:21（CST）**（云端分支 `cloud/20261206-report-polish`）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（按用户授权局部增强 §1.5，清简图 1-7）** | 1.1–1.4、1.5 前半段及 1.6 正文均锁定未动；按用户明确要求强化了 **§1.5 Palantir 与 Orbisarium 护城河壁垒论证**（呼应 §1.2 Watson 案例，写清三层结构壁垒），并去除图 1-7（`team-showcase-01`）画内顶栏与底部小字备注以突出主体图形。8 图 + 1 表。 |
| **第 2 章　需求分析与使用体验** | **已全面重构与升级（完成）** | 保留值班工程师场景（Azure Cobalt 200 / OpenAI / FlashAttention-2）与全部 5 图：`2.1` 补全三层研究需求阶梯（**2.1.1 单点纵深研究** / **2.1.2 多源交叉核验与多视角观察** / **2.1.3 跨源聚合与时代机遇主动发现** + **表 2-2**）；`2.2` 升级为从 Chatbot 走向**理解并受控操作 App 本身的系统原生 Agent**及分层权限边界；`2.3` 结合 2026 年 **Grok Bot、OpenAI Dots 与 Codex Cloud（2027 云端主线）、Meta Muse、Anthropic Claude Duet/Managed Agents** 真实一手来源论证「云端 Agent + 云电脑 + 云数据库」目标演进方向，同时坚守本机优先免费底座与四类状态边界；`2.4` 坦诚界定图 2-4 为早期验证界面并阐明目标态 Ion 演进为极简直觉的**统一总控 Agent（用户的眼睛）**；`2.5`–`2.6` 同步对齐结构化四要素研究笺、参与者边界、**表 2-3**（用例）与 **表 2-4**（需求追踪矩阵）。5 图 + 4 表。 |
| **第 3 章　系统设计（35% 最高权重）** | **已深度重构与补图（完成）** | 保留全部 7 幅原有图并**新增 3 幅统一风格矢量图**（共 10 图 + 6 表），正文零「见图/如下图」：`3.1` 拆出 **Frontend（3.1.1）/ API（3.1.2）/ Backend（3.1.3）** 独立子节；`3.2` 补齐 **ER 模型图（图 3-5）**、**五类真实 SQLite 索引加速与英伟达/黄仁勋抽象×实例数据流对照图（图 3-6）**、**Library 局部关系图可视化设计（图 3-7，基于 `GraphModal.tsx`/`layout.ts`）**；`3.3`–`3.6` 顺延图号至图 3-8~3-10 并丰满 3.6 跨会话记忆与导出边界；全部新旧展示图已去除画内标题与周边小字备注并紧裁画布。 |
| **第 4 章　核心实现与验证（30%）** | **已大幅充实并补图（完成）** | 消除“0 图”短板（1 图 + 4 表）：`4.2` 拆为 **4.2.1 前端安全渲染/滚动锚定/Local Graph 实现**与 **4.2.2 API 鉴权网关/同事务版本锁/UTF-16 锚点实现**，新增 **前后端与 API 写入校验执行时序图（图 4-1，已去顶栏与底注紧裁）**；细化 `4.3` 双文摘录 `_excerpt` 源码实现；保留全部 2026-12-06 自动化实测、M2 延迟采样、4 项缺陷修复及 3 步评阅复验命令。 |
| **第 5 章　用户验收与反馈（5%）** | **已精修（待真实外部试用）** | 清晰呈现两轮独立试用方案、英伟达反例+抽证盲测设计与缺陷分流闭环；表 5-1 严格区分「3 项已完成内部走查改进」与「待开展外部盲测」，未编造任何外部用户反馈。 |
| **第 6 章　成员体会与结项依据** | **待 3 位队友补写个人体会** | 已补齐 6.1 团队总结与 6.2 蒙志侨个人体会；**李思远、李嘉、王博文** 留有明确待补标记（本轮未改第 6 章）。 |
| **附录　关键实现与图像来源** | **已完成（同步更新附录 B 与参考文献）** | 4 段真实核心边界代码节选 + 附录 B 补充图 3-6 复用黄仁勋 CC BY 4.0 裁切肖像许可说明与新图说明 + **71 条实证参考资料**（新增 `〔65〕`~`〔71〕` 对应 2026 年云端 Agent 行业一手来源）。 |

## 3. 最近一次云端接力记录（`cloud/20261206-report-polish`）

- **本次修改范围**：精修 `swe-report/Orbisarium团队项目报告.md` 第 1.5 节（按用户授权）与第 2–5 章、附录 B 许可补充，新增 4 幅统一风格可编辑 SVG/PNG，去除全部 9 幅含顶栏/底注插图（4 幅新图 + 5 幅 `team-showcase-01..05`）中的画内 `ORBISARIUM` 标题栏与周边小字备注并紧裁画布重绘 2x PNG；**全面升级第 2 章**（`2.1.1–2.1.3` 三层研究需求阶梯 + `表 2-2`，`2.2` 系统原生可操作 Agent，`2.3` 云端 Agent+云电脑+云数据库行业趋势与本机优先边界并补充实证引用 `〔65〕`~`〔71〕`，`2.4` 界定早期原型界面与目标态极简总控 Ion，`2.5`–`2.6` 同步对齐四要素研究笺、表 2-3 与表 2-4），同步更新 `HANDOFF.md`；**未改动**第 1.1–1.4/1.6 节正文、第 6 章、源码或 DOCX/PDF 文件。
- **涉及清简与新增的 9 幅矢量插图（均位于 `swe-report/design-media/`，含 `.svg` + 2x `.png`）**：
  1. `team-er-indexes.svg/.png`（图 3-5）：SQLite 三轴核心 ER 模型与 5 类真实索引落点（已去顶栏与底注，紧裁 `1424×924`）；
  2. `team-dataflow-concrete.svg/.png`（图 3-6）：抽象数据流四阶段 × 第 1 章英伟达/黄仁勋（复用 CC BY 4.0 裁切肖像）、Nebius、CoreWeave 真实案例落库对照（已去顶栏与底注，紧裁 `1428×906`）；
  3. `team-local-graph.svg/.png`（图 3-7）：基于 `GraphModal.tsx` 与 `layout.ts` 的 Library 局部关系图（已去顶栏与底注，紧裁 `1418×830`）；
  4. `team-write-sequence.svg/.png`（图 4-1）：前后端 × API × SQLite 写入校验五泳道执行时序图（已去顶栏、底注与底部悬空生命线尾段，紧裁 `1416×934`）；
  5. `team-showcase-01..05.svg/.png`（图 1-7、图 2-1、图 3-3、图 3-1、图 3-9）：均已移除画内 `ORBISARIUM` 与右上角副标题，另移除图 1-7 底部「云端为候选部署」与图 3-3 底部「圆角框：处理 双线框：存储 箭头：数据」（均已在上下文正文说明），紧裁 `viewBox` 并保留 `"LXGW WenKai","Kaiti SC"` 为 macOS 优先字体（Linux 预览优雅回退至 `Noto Sans CJK SC`）。
- **本次验证结果**（均已通过）：
  - 全部 9 幅更新后的 2x PNG 均已逐幅人工视觉复核（零截断、零线字重叠、边距均匀、主体图形更突出）；
  - 全仓全部 **20 幅 `team-*.svg`** 均通过 XML 校验、4 参数 `viewBox` 校验、`生成印刷插图.py` 自包含规则校验、同名 `.png` 存在性校验，且全库零残留 `ORBISARIUM` 画内顶栏文字；
  - 全文 **24 张图**（8+5+10+1）顺序连贯、PNG 全部存在、图题与 alt 文本完全一致，第 2–4 章每幅图上下均有自然承接正文；
  - **16 张表**（表 1-1、表 2-1~2-4、表 3-1~3-6、表 4-1~4-4、表 5-1）编号连续、正文引用全部命中且全部保持 3 列宽度；
  - **71 条参考资料** `〔1〕`~`〔71〕` 全部引用且定义无缺失、无冗余；
  - 第 2–5 章零「见图 / 如下图 / 上图 / 下图 / 如图所示 / 如下表」，第 2–4 章普通中文正文零中英文间多余空格，Markdown 语法平衡。

## 4. 尚未完成的收口动作（回本机后按顺序）

1. **[本机 Mac · 合并云端分支]** 拉取并审阅 `cloud/20261206-report-polish`，确认满意后合并入 `main`：
   ```bash
   git fetch origin
   git diff main..origin/cloud/20261206-report-polish --stat
   git checkout main && git merge --ff-only origin/cloud/20261206-report-polish
   ```
2. **[Cloud 或本机均可]** 收集并填入 **李思远、李嘉、王博文** 的个人体会（§6.2）与学号；如希望第 4 章再补 1 张本机课程版或 Local Graph 真实界面截图，可在回本机后顺手截取插入。
3. **[仅本机 Mac]** 终稿定版后，重新执行矢量插图与 DOCX 重建（Cloud 未重建 DOCX/PDF；本次新增 4 幅 `team-*.svg`，`生成印刷插图.py` 将自动处理全部 **20 幅** SVG 转曲）：
   ```bash
   PY=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3
   OUT_VEC=$(mktemp -d) && OUT_DOC=$(mktemp -d)
   $PY -B swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
   $PY -B swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
   ```
4. **[仅本机 Mac · WPS]** 用 WPS 打开最新 `Orbisarium团队项目报告.docx`，补填三位组员学号 → 执行「更新整个目录」（本轮优化了多个二级与三级标题，必须更新目录）→ 导出最终核版 PDF → 逐页检查封面、目录页码、图题同页、表格分页与双面打印效果。
5. **[仅本机 Mac]** 在 `demo/` 中执行一次干净安装与 `npm --prefix webui run build:course` + `course_preview` 实启复验，然后将最终 Word/PDF、`demo/`（不含 `.venv`/`node_modules`/`.runtime`）与简明安装说明整理进 `submission/Orbisarium：主动研究伙伴+蒙志侨/`。
6. **[本机收工后 · 交课后]** 把公开仓 `swe-report/` 里的 DOCX/PDF 替换为脱敏封面并推送至 GitHub 与 Gitee。

## 5. 已验证的测试与环境基线（2026-12-06）

- `demo/tests/test_course_preview.py`（11）+ `demo/tests/test_workbench_reading_loop.py`（7）：**18 passed**
- `app/tests/test_workbench_reading_loop.py`（7）+ `app/tests/test_reading_note_tool.py`（9）+ `app/tests/test_reading_stream_agent.py`（43）+ `app/tests/test_research_application.py`（19）：**78 passed**
- 报告正文 **24 张配图**全部存在、0 缺失（含 20 幅 `team-*.svg` 可编辑矢量源与对应 PNG）；回本机后需重跑 `生成印刷插图.py` 与 `生成校样.py` 以同步最新正文与 4 幅新图到 DOCX/PDF。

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
