# Orbisarium

**Orbisarium** 是一个独立的个人研究工作台：持续观察世界的变化，把分散在不同领域、新旧资料里的线索放在一起核查，发现值得深究的问题或机会，并长期保留原文版本、依据链与判断修订。Agent 协助找材料、查反例、推进调查；研究状态归应用而非某个模型会话，未经审阅的推断不会自动变成正式事实。

> 完整产品愿景、研究方法、系统设计与演进路线见 [Orbisarium.md](Orbisarium.md)；工程协作约定与当前迭代进度见 [AGENTS.md](AGENTS.md) 与 [HANDOFF.md](HANDOFF.md)。

## 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| [Orbisarium.md](Orbisarium.md) | 产品主文档（完整愿景、多信息融合案例、需求边界、系统架构与实施路线）。 |
| [app/](app/) | 主工程源码：统一阅读工作台（React + TypeScript + FastAPI + SQLite）、公开阅读模式、版本绑定批注、局部关系图、Kernel 价值分层与受控 Agent / Ion 运行时。详细入口见 [app/README.md](app/README.md) 与 [app/docs/context/current-progress.md](app/docs/context/current-progress.md)。 |
| [docs/visual-authoring/](docs/visual-authoring/) | 架构图与技术可视化共用的 `visual-authoring` 规范、色板与图标资源。 |
| `orbi-run` / `启动 Orbisarium.command` / `启动 Orbisarium.bat` | 跨平台一键启动入口（macOS / Linux / Windows）。 |

## 快速启动

### 方式一：双击图标直接启动（开箱即用）

- **macOS**：双击根目录 **`启动 Orbisarium.command`**
- **Windows**：双击根目录 **`启动 Orbisarium.bat`**

首次运行会自动创建本地虚拟环境并安装轻量 Python 依赖，服务就绪后自动打开默认浏览器（无需 Node.js，无需配置 API Key 即可离线体验阅读流、版本绑定批注、过期拦截、局部关系图与本地双文摘录）。

### 方式二：命令行一行启动（`orbi-run`）

```bash
# macOS / Linux（首次自动初始化，之后秒启）
./orbi-run

# Windows PowerShell / CMD
.\orbi-run.cmd

# 若已执行 pip install -e app，可在任意目录直接运行：
orbi-run
```

常用参数：`orbi-run --port 5260`（端口被占用时自动递增寻找空闲端口）、`orbi-run --proxy http://127.0.0.1:7892`（可选代理）、`orbi-run --no-browser`、`orbi-run --check`（无阻塞自检）。

> **启用可选的 OpenAI Agents API**：参考 [app/.env.example](app/.env.example) 在 `app/.env.local` 填入限额 `OPENAI_API_KEY` 与 `ORBISARIUM_AGENT_ID`（macOS/Linux 执行 `chmod 600 app/.env.local`，**严禁提交到 Git**），重启 `orbi-run` 后在分屏 Ion 中切换对应模型即可体验受控核验问答与逐字高亮回跳；未配置密钥时全程离线可用。

## 开发与测试

```bash
# 一键健康自检（隔离状态目录或默认本地状态）
./orbi-run --check

# 后端核心测试（在 app/ 下）
app/.venv/bin/python -m pytest app/tests/test_agent_runtime.py app/tests/test_reading_graph_entities.py

# 前端构建与类型检查（需 Node 22+）
npm --prefix app/webui run typecheck
npm --prefix app/webui test
```

## 课程归档与历史快照

- **华中科技大学《软件工程》（2026）结课归档**：完整课程项目报告（封面已脱敏）、独立离线课程演示版 `demo/` 与交付脚本已冻结在 Git 标签 [`swe-2026-submission`](https://github.com/GeorgeMENGLeMon/orbisarium/tree/swe-2026-submission)，并同步冻结于 Gitee 课程归档仓：[hust-software-engineering-2026](https://gitee.com/zhinengruanjiangongcheng/hust-software-engineering-2026)。
- **早期历史分支**：2026-12-06 之前的开发历史归档于 `legacy/archive-20261206` 与 `legacy/main-before-20261206`。
