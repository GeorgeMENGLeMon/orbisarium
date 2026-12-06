# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-07 06:15（CST）**（已将 PR #19 第二轮出版稿与全文人味行文精修统一合入 `main`，报告封面与实测日期统一为 **2026年12月6日**）

## 1. 当前首要目标与硬截止时间

- **当前第一优先级**：完成华中科技大学《软件工程》课程最终交付（详见 [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md)）：
  - **纸质版**：每组 1 份，**双面打印**，各班学委收齐后于 **2026-12-07 15:00 前**送至新大楼 3042（去之前先给老师发信息）。
  - **电子版**：组长于 **2026-12-07 前**发到老师邮箱（注意核实原通知邮箱，转贴中 `盲se_2014@sina.com` 首字疑为复制错误），打包内容为：**电子报告（Word/PDF）+ 能基本正常运行的系统代码（推荐 `demo/` 与根目录 `orbi-run`）+ 简明安装运行说明**，文件夹按「选题名称+组长姓名」命名。
- **交完作业后的下一步**：对公开仓库（GitHub + Gitee）中的报告封面进行脱敏，然后回到主工程 `app/` 继续推进研究闭环。

## 2. 团队项目报告各章进度（`swe-report/Orbisarium团队项目报告.md`）

| 章节 | 当前状态 | 说明与待办 |
| --- | --- | --- |
| **第 1 章　项目背景与计划** | **已定稿（8 图、2 表）** | `§1.1` 保留 Skills/Harness/Loop 开篇与 2026 年 11 月英伟达案例；`§1.6` 消除 `表1-1`/`图1-8` 连排并补足收束段。 |
| **第 2 章　需求分析与使用体验** | **已精修（13 图、4 表）** | 含品牌时间轴（图2-7）、端云托管流（图2-8）、最新阅读与分屏 Ion 实屏（图2-9、2-10）及研究飞轮（图2-11）；已去除免责腔并转为自然「我们」口吻。 |
| **第 3 章　系统设计** | **已精修（18 图、8 表）** | 设置实屏为图3-3；会话校验、前缀结构、预算预占与边缘检索均配独立矢量图；去除行内标签式括号与冗余重复句。 |
| **第 4 章　核心实现与验证** | **已精修（6 图、5 表）** | 消除审计日志残留腔，`§4.4` 与 `图4-6` 统一为 `Apple M2 本机环境` + `2026年12月6日` 核心套件回归（18 / 93 / 70）。 |
| **第 5 章　用户验收与反馈** | **已精修（1 图、1 表）** | `图5-1` 为两轮独立试用与撤证方案；重写 `§5.4` 为温润有力的团队总结。 |
| **第 6 章　团队分工与体会** | **已精修（0 图、1 表）** | **§6.1 表 6-1** 按王博文、蒙志侨、李思远、李嘉排序；**§6.2 体会** 改为真实自然的学生团队口吻。 |
| **附录　关键实现与图像来源** | **已完成（4 代码卡、74 参考资料）** | `附录B` 逐字对齐 46 幅插图（含品牌 Icon 许可登记），正文 0 加粗、0 蓝链、74/74 引用闭环。 |

## 3. 最近一次云端合流与精修记录（`main`）

1. 已合入 PR #19 全部两轮成果（4 处真实后端 Bug 修复 + 回归测试、15 幅新增/重绘高分图、全部 67 个单行图表题、0 节尾图表、0 连排图表、自动页码目录、Word 原生浅色代码卡）；
2. 已完成第 2–6 章及附录 A/B 的**全文人味行文精修**（清理过程残留词与机械公文腔，自然融入「我们 / 我们团队」主体感，重绘同步 `图4-6`）；
3. 已将封面默认日期、校样日期、`图4-6` 与正文实测日期全面统一为 **`2026年12月6日`**，并重新生成与校验最新 `Orbisarium团队项目报告.docx` 与 `.pdf`。

## 4. 终审与交课收口

```bash
python swe-report/build-tools/生成校样.py --source swe-report/Orbisarium团队项目报告.md --team-wps --date 2026年12月6日 --outdir proof --preview-pdf
python swe-report/build-tools/检查图表编排.py --source swe-report/Orbisarium团队项目报告.md --pdf proof/Orbisarium团队项目报告.pdf --docx proof/Orbisarium团队项目报告.docx
python swe-report/build-tools/检查PDF版面.py proof/Orbisarium团队项目报告.pdf
```

1. **[云端 · 终审完成]** 已基于 `main@cb0f6a5` 逐页核对 92 页。参考[全 92 页逐页视觉终审结论表](swe-report/全92页逐页视觉终审结论表.md)查看补图、续表、净空、目录及回归结果。终审分支为 `cloud/20261207-final-print-audit`。
2. **[本机 Mac · WPS 最终核版与双面打印]** 拉取最新 `origin/main`，用 WPS 打开 `swe-report/Orbisarium团队项目报告.docx` → 核对封面日期 **`2026年12月6日`**、组名与四位学号 → 右键目录 **「更新整个目录」** → 导出最终双面打印 PDF；
3. **[本机 Mac · 组装交付包与同步 Gitee]** 整理 `submission/Orbisarium：主动研究伙伴+蒙志侨/`（最新 `.docx` + `.pdf` + 干净源码 `app/`、`demo/`、`orbi-run`、`启动 Orbisarium.command/.bat` + `README.md`，剔除 `.venv`/`node_modules`/`.runtime`/`.env.local`），核实老师原通知邮箱后发送；同步推至 Gitee `main`。
4. **[交课后]** 把公开仓 `swe-report/` 里的 DOCX/PDF 替换为脱敏封面并推送。

## 5. 当前统一 `main` 测试与报告基线

- `demo/` 核心后端 2 组：**18 passed**（完整套件 91 passed）
- `app/` 报告核心 6 组后端（含 `test_agent_runtime.py`、`test_reading_graph_entities.py`）：**93 passed**
- `app/webui` 阅读流核心 3 组 Vitest：**70 passed**，`tsc --noEmit` 0 错
- `./orbi-run --check`：`OK | ui=reading-stream | items=7 | graphNodes=11 | libraryCandidates=2`
- 报告指标：**46 幅图 + 21 张表 + 74 条参考资料**；0 节尾图表、0 连排图表、0 两行图表题、0 正文加粗、0 目录页码错位。

## 6. 双仓同步命令速查（本机）

```bash
# 1. 拉取并合并云端分支（见第 4 节第 1 步）
git fetch origin
   git switch cloud/20261207-architecture-print-review
   git pull --ff-only origin cloud/20261207-architecture-print-review

# 2. 推送 GitHub main
git push origin main

# 3. 将干净工作树无私史同步到 Gitee main
git checkout gitee-main
git read-tree --reset -u main
git commit -m "sync: update clean workspace from main"
git push gitee gitee-main:main
git checkout main
```
