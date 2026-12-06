# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-06 22:25（CST）**（云端分支 `cloud/20261206-report-polish`）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿并补齐 NABCD 与可行性** | 1.1–1.4、1.5 前半段及 1.6 正文均锁定未动；强化了 **§1.5 护城河壁垒**，并新增 **§1.7 NABCD 需求定位（表 1-2）与技术/经济/操作可行性分析**（成员分工按要求放在第 6 章，不放第 1 章）。8 图 + 2 表。 |
| **第 2 章　需求分析与使用体验** | **已完成（含 UML 用例图）** | 保留值班工程师场景与全部 5 图并嵌入 **图 2-6**（`team-uml-usecase`）：`2.1` 补开头**需求分析概述**与三层研究需求阶梯（`2.1.1`–`2.1.3` + `表 2-2`）；`2.2` 系统原生可操作 Agent；`2.3` 2026 年云端 Agent 趋势（`〔65〕`~`〔71〕`）与本机优先底座；`2.4` 界定图 2-4 为早期验证界面并阐明目标态极简总控 Ion；`2.5`–`2.6` 完整嵌入 **UML 用例图（图 2-6）** 并逐字对齐 `表 2-3`/`表 2-4`。6 图 + 4 表。 |
| **第 3 章　系统设计（35% 最高权重）** | **已完成（含 UML、Kernel 热冷分层与 KV-Cache 优化）** | 共 **13 图 + 8 表**：`3.1.4` 嵌入 **UML 类图（图 3-4）**；`3.2` 涵盖换版锚定（图 3-5）、ER 索引（图 3-6）、四表字段字典（表 3-4）、英伟达实例数据流（图 3-7）与简洁版 Local Graph（图 3-8）；`3.3` 涵盖受控回合（图 3-9）、**UML 三轨状态机（图 3-10）**、**§3.3.2 Kernel 概率价值打分与热/温/冷分层及 Reheat 唤醒（图 3-11 + 表 3-5）**、**§3.3.3 Agent 三段式不可变前缀共享与 KV-Cache 优化**；`3.4`–`3.5` 为云端边界（图 3-12）、双引文回跳（图 3-13）与表 3-6~3-8；**§3.6.1** 补远期**多边缘节点 RAG 有向图关注库**扩展构想。 |
| **第 4 章　核心实现与验证（30%）** | **已补齐编码规范与测试用例明细** | 1 图 + 5 表：`4.1` 补**工程编码规范与双仓版本管理纪律**（回本机可插 Gitee 签入截图）；`4.2` 拆前后端实现与写入校验时序图（图 4-1）；`4.4` 补五类测试方法说明、**9 条真实 `pytest` 核心测试用例明细表（表 4-4）**、缺陷修复表（表 4-5）与综合结果分析。 |
| **第 5 章　用户验收、反馈与全文总结** | **结构已对齐模板（待真实外部试用）** | 保留 5.1–5.3 与表 5-1（零编造外部反馈），并把原 6.1 归位升级为 **§5.4 全文总结与演进展望**，严格贴合官方模板「5 总结：用户反馈 + 全文总结」。 |
| **第 6 章　团队分工与体会** | **已完成（团队统一体会）** | **§6.1 表 6-1** 按王博文、蒙志侨、李思远、李嘉排序，已删去「兼项目统筹」，成员姓名只出现在第 1 列；**§6.2 体会**改为团队统一体会（可靠性细节、契约解耦、四类状态工程诚实、跨模块交流），无待补占位。若任课老师严格要求逐人体会，可回本机在 §6.2 末尾各补 1–2 句。 |
| **附录　关键实现与图像来源** | **已完成** | 4 段真实核心边界代码节选 + 附录 B 许可说明（已同步图 3-7 引用与 UML 说明）+ **71 条实证参考资料**（`〔1〕`~`〔71〕`）。 |

## 3. 最近一次云端接力记录（`cloud/20261206-report-polish`）

- **最新一轮（12-06 晚 · Kernel 概率筛选与热冷分层 + KV-Cache + 边缘 RAG 有向图）**：新增核心架构节 **§3.3.2 Kernel 信息价值概率筛选打分与热冷分层存储设计**（五维打分模型 `P(V=1 | x, Q)` 与效用 `U(a)`、三级热/温/冷表 **表 3-5**、零删除冷热唤醒 Reheat 闭环，以及新绘矢量架构图 **图 3-11 `team-kernel-hot-cold.svg/.png`**）、**§3.3.3 Agent 推理上下文三段式不可变前缀共享与 KV-Cache 优化设计**，以及 **§3.6.1 多边缘节点 RAG 有向图关注库扩展构想（远期目标）**；同步顺延 `图 3-12`、`图 3-13` 与 `表 3-6`–`表 3-8`。
- **前一轮（12-06 晚 · UML 三图合入）**：从 `origin/main`（`cddb462`）原样引入并逐图复核三幅 UML 矢量图（`team-uml-usecase`、`team-uml-class`、`team-uml-state`），嵌入为图 2-6、图 3-4、图 3-10，并同步对齐源码签名与图序。
- **本次验证结果**（均已通过）：
  - 全仓 **24 幅 `team-*.svg`** 均通过 XML、4 参数 `viewBox`、自包含引用与零画内 `ORBISARIUM` 顶栏校验；
  - 全文 **28 张图**（8+6+13+1）顺序连贯、PNG 全部存在；
  - **21 张 3 列表**（表 1-1~1-2、表 2-1~2-4、表 3-1~3-8、表 4-1~4-5、表 5-1、表 6-1）编号连续、正文引用完整；
  - **71 条参考资料** `〔1〕`~`〔71〕` 全部引用且定义无缺失、无冗余；
  - 全篇零「评阅教师/课程交付」残留词、第 2–6 章零「见图/如下图」指向词、普通中文正文零中英文间多余空格、零待补占位符。

## 4. 尚未完成的收口动作（回本机后按顺序）

1. **[本机 Mac · 合并云端分支与 `main` 新代码]** 因 `main` 新增了代码提交（`ca85ac7`、`737329c`、`8dee966`）与 `cddb462`（已在云端分支完整吸收 3 张 UML 图），回本机合并时以云端分支的 `Orbisarium团队项目报告.md` 与 `HANDOFF.md` 为准（6 个 UML 图文件字节一致无冲突）：
   ```bash
   git fetch origin
   git checkout main && git pull --ff-only origin main
   git merge --no-commit origin/cloud/20261206-report-polish || true
   git checkout origin/cloud/20261206-report-polish -- swe-report/Orbisarium团队项目报告.md HANDOFF.md
   git add swe-report/Orbisarium团队项目报告.md HANDOFF.md
   git commit -m "merge: integrate cloud report polish and UML diagrams into main"
   ```
2. **[本机 Mac · WPS]** 在封面补填组员学号（§6.2 已改为团队统一体会，无需再收集个人体会）；如需把 `main` 上最新的 `orbi-run` 一键启动与 `demo_ui.html` 新闭环界面补充到第 4 章，可在合并后实跑 `pytest` 与截屏微调 §4.1/§4.4。
3. **[仅本机 Mac]** 终稿定版后，重新执行矢量插图与 DOCX 重建（Cloud 未重建 DOCX/PDF；`生成印刷插图.py` 将自动处理全部 **24 幅** `team-*.svg` 转曲）：
   ```bash
   PY=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3
   OUT_VEC=$(mktemp -d) && OUT_DOC=$(mktemp -d)
   $PY -B swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
   $PY -B swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
   ```
4. **[仅本机 Mac · WPS]** 用 WPS 打开最新 `Orbisarium团队项目报告.docx`，补填三位组员学号 → 执行「更新整个目录」（本轮新增了多个二级与三级标题，必须更新目录）→ 导出最终核版 PDF → 逐页检查封面、目录页码、图题同页、表格分页与双面打印效果。
5. **[仅本机 Mac]** 在 `demo/` 中执行一次干净安装与 `npm --prefix webui run build:course` + `course_preview` 实启复验，然后将最终 Word/PDF、`demo/`（不含 `.venv`/`node_modules`/`.runtime`）与简明安装说明整理进 `submission/Orbisarium：主动研究伙伴+蒙志侨/`。
6. **[本机收工后 · 交课后]** 把公开仓 `swe-report/` 里的 DOCX/PDF 替换为脱敏封面并推送至 GitHub 与 Gitee。

## 5. 已验证的测试与环境基线（2026-12-06）

- `demo/tests/test_course_preview.py`（11）+ `demo/tests/test_workbench_reading_loop.py`（7）：**18 passed**
- `app/tests/test_workbench_reading_loop.py`（7）+ `app/tests/test_reading_note_tool.py`（9）+ `app/tests/test_reading_stream_agent.py`（43）+ `app/tests/test_research_application.py`（19）：**78 passed**（`main` 上另有新增 `test_agent_runtime.py`，合并回本机后一并实跑复验）
- 报告正文 **28 张配图**全部存在、0 缺失（含 **24 幅** `team-*.svg` 可编辑矢量源与对应 PNG）；回本机后需重跑 `生成印刷插图.py` 与 `生成校样.py` 以同步最新正文与全部新图到 DOCX/PDF。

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
