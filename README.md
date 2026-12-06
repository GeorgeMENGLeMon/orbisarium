# Orbisarium

**Orbisarium** 是一个独立的个人研究工作台：持续观察世界的变化，把分散在不同领域、新旧资料里的线索放在一起核查，发现值得深究的问题或机会，并长期保留原文版本、依据链与判断修订。Agent 协助找材料、查反例、推进调查；研究状态归应用而非某个模型会话，未经审阅的推断不会自动变成正式事实。

> 完整产品愿景、研究方法、系统设计与演进路线见 [Orbisarium.md](Orbisarium.md)；云端与本机接力约定及最新任务进度见 [AGENTS.md](AGENTS.md) 与 [HANDOFF.md](HANDOFF.md)。

## 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| [Orbisarium.md](Orbisarium.md) | 产品主文档（完整愿景、多信息融合案例、需求边界、系统架构与实施路线）。 |
| [app/](app/) | 主工程源码：统一阅读工作台（React + TypeScript + FastAPI + SQLite）、公开阅读模式、版本绑定批注、局部关系图与最新阅读流 / Ion Demo。进度见 [app/docs/context/current-progress.md](app/docs/context/current-progress.md)。 |
| [demo/](demo/) | 独立离线可运行的课程演示版（零密钥、合成示例数据，可验证时间线阅读、人物目录、收藏、版本批注与重启持久化）。 |
| [swe-report/](swe-report/) | 软件工程最终团队项目报告唯一目录：包含最新 [Markdown](swe-report/Orbisarium%E5%9B%A2%E9%98%9F%E9%A1%B9%E7%9B%AE%E6%8A%A5%E5%91%8A.md)、可编辑 [Word](swe-report/Orbisarium%E5%9B%A2%E9%98%9F%E9%A1%B9%E7%9B%AE%E6%8A%A5%E5%91%8A.docx)、[PDF](swe-report/Orbisarium%E5%9B%A2%E9%98%9F%E9%A1%B9%E7%9B%AE%E6%8A%A5%E5%91%8A.pdf)、全部正文配图与可编辑 SVG、排版脚本及 [作业评分与提交要求](swe-report/delivery-and-grading.md)。 |
| [docs/visual-authoring/](docs/visual-authoring/) | 报告与架构图共用的 `visual-authoring` 绘图规范、色板与图标资源。 |
| [submission/](submission/) | 最终交课目录出口与核对清单（[submission/README.md](submission/README.md)）。 |

## 快速启动（极简一键运行）

### 方式一：双击图标直接启动（最简单，推荐评阅老师使用）

- **macOS**：直接双击仓库根目录的 **`启动 Orbisarium.command`**
- **Windows**：直接双击仓库根目录的 **`启动 Orbisarium.bat`**

首次运行会自动创建本地虚拟环境并安装轻量 Python 依赖，服务就绪后**自动打开默认浏览器**（无需 Node.js，无需配置 API Key 即可离线体验阅读、版本绑定批注、过期拦截与本地双文摘录）。

### 方式二：命令行一行启动（`orbi-run`）

在仓库根目录直接执行：

```bash
# macOS / Linux（首次自动初始化，之后秒启）
./orbi-run

# Windows PowerShell / CMD
.\orbi-run.cmd

# 若已执行 pip install -e app，可在任意目录直接运行：
orbi-run
```

常用参数：`orbi-run --port 5260`（端口被占用时会自动递增寻找空闲端口）、`orbi-run --proxy http://127.0.0.1:7892`（如需代理访问 OpenAI Agents API）、`orbi-run --no-browser`、`orbi-run --check`（无阻塞自检）。

> **启用可选的 OpenAI Agents API**：参考 [app/.env.example](app/.env.example) 在 `app/.env.local` 填入限额 `OPENAI_API_KEY` 与 `ORBISARIUM_AGENT_ID`（macOS/Linux 执行 `chmod 600 app/.env.local`），重启 `orbi-run` 后点击底栏 Ion 图标并开启「开启 OpenAI 对话」，即可体验单文核验问答、MIT News ↔ 论文「跨文章综合」与逐字高亮回跳；不配置密钥时全程离线可用。

### 方式三：运行独立 React 课程合成版（`demo/`，离线零密钥）

要求 Python `>=3.11`（推荐 3.12）与 Node `^22.12.0 || >=24.0.0`：

```bash
cd demo
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps -e .
npm --prefix webui ci --ignore-scripts
npm --prefix webui run build:course
.venv/bin/python -m course_preview --port 5193
```

打开 `http://127.0.0.1:5193`，详细使用与测试说明见 [demo/README.md](demo/README.md)。其他高级主工程入口见 [app/README.md](app/README.md)。

### 3. 重建课程报告 Word（`swe-report/`）

```bash
PY=python3
OUT_VEC=$(mktemp -d)
OUT_DOC=$(mktemp -d)
$PY swe-report/build-tools/生成印刷插图.py swe-report "$OUT_VEC"
$PY swe-report/build-tools/生成校样.py --team-wps --date 2026年12月7日 --office-vectors "$OUT_VEC" --outdir "$OUT_DOC"
```

## 历史分支说明

- 本仓库 `main` 仅保留当前清晰结构与在用文件。
- 此前的所有历史开发分支与旧版 `main` 均已完整归档在 `legacy/archive-20261206`（GitHub 另保留原 `main` 指针 `legacy/main-before-20261206`），未丢失任何提交记录。
