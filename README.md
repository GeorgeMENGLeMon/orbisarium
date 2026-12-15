# Orbisarium

**Orbisarium** 是一个独立的个人研究工作台：持续观察世界变化，跨领域核查新旧资料，长期保留原文版本、依据链与判断修订。Agent 协助查找材料、核对反例与推进调查；研究状态归应用而非某个模型会话，未经审阅的推断不会自动变成正式事实。

> **核心导航**：
> - 产品愿景与总规格：[Orbisarium.md](Orbisarium.md)
> - 当前里程碑与实测状态：[HANDOFF.md](HANDOFF.md)
> - 开发者速查与源码地图：[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)
> - Agent 协作约定：[AGENTS.md](AGENTS.md) · [app/AGENTS.md](app/AGENTS.md) · [app/webui/AGENTS.md](app/webui/AGENTS.md)

## 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| [Orbisarium.md](Orbisarium.md) | 产品主文档（完整愿景、多信息融合案例、需求边界、系统架构与实施路线）。 |
| [HANDOFF.md](HANDOFF.md) | 当前跨设备研发进度、已实现/自动化实测/待本机验收清单。 |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | 一页式开发手册：活跃源码地图、前后端运行/测试/打包命令与回归红线。 |
| [app/](app/) | 主工程代码与研究语料：Reading Stream 工作台（React 19 + TypeScript + FastAPI + SQLite）、只读个人工作库投影 + 旁路 overlay、Living Library 档案、Observatory 建档与观察简报、局部关系图、Kernel 评分与受控 Ion 运行时。详见 [app/README.md](app/README.md) 与 [app/docs/README.md](app/docs/README.md)。 |
| [docs/visual-authoring/](docs/visual-authoring/) | 架构图与技术可视化共用的 `visual-authoring` 规范、色板与图标资源。 |
| `orbi-run` / `启动 Orbisarium.command` / `启动 Orbisarium.bat` | 跨平台一键启动与健康自检入口（macOS / Linux / Windows）。 |

## 快速启动

### 方式一：双击图标启动（开箱即用）

- **macOS**：双击根目录 **`启动 Orbisarium.command`**
- **Windows**：双击根目录 **`启动 Orbisarium.bat`**

首次运行会自动创建本地虚拟环境并安装轻量 Python 依赖，服务就绪后自动打开浏览器（无需 Node.js，无需 API Key 即可离线运行）。

### 方式二：命令行启动（`orbi-run`）

```bash
# 默认模式：检测到本机工作库 (~/.local/share/getinformation/lean-v01/state) 时
# 以 SQLite mode=ro 只读挂载，交互增量写入独立旁路 ~/.local/share/orbisarium/overlay/；
# 干净机器自动回退 7 篇隔离演示模式
./orbi-run

# 强制进入 7 篇隔离演示模式（不读取本机工作库）
./orbi-run --demo

# 无阻塞健康自检（使用临时旁路，不改动只读原库）
./orbi-run --check
./orbi-run --demo --check

# Windows PowerShell / CMD
.\orbi-run.cmd
```

常用参数：`--port 5260`（端口占用时自动递增查找空闲端口）、`--proxy http://127.0.0.1:7892`、`--no-browser`。

> **启用可选的 OpenAI Agents API**：参考 [app/.env.example](app/.env.example) 在 `app/.env.local` 配置限额 `OPENAI_API_KEY` 与 `ORBISARIUM_AGENT_ID`（macOS/Linux 执行 `chmod 600 app/.env.local`，**严禁提交到 Git**）。标记 `privacy_scope="private"` 的仅本地条目会在预算账本前硬返回 HTTP `403`，绝不外发。

## 开发与验证

完整开发架构与注意事项见 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)。常用验收命令：

```bash
# 后端核心测试（零外网、零密钥）
app/.venv/bin/python -m pytest -v \
  app/tests/test_observatory_library.py \
  app/tests/test_workspace_reading_stream.py \
  app/tests/test_agent_runtime.py \
  app/tests/test_reading_graph_entities.py \
  app/tests/test_reading_stream_demo.py

# 前端类型检查、单测与预编译阅读台静态包
npm --prefix app/webui run typecheck
npm --prefix app/webui test
npm --prefix app/webui run build:reading-stream
```

## 课程归档与历史快照

- **华中科技大学《软件工程》（2026）结课归档**：完整课程项目报告（封面已脱敏）、独立离线课程演示版 `demo/` 与交付脚本冻结在 Git 标签 [`swe-2026-submission`](https://github.com/GeorgeMENGLeMon/orbisarium/tree/swe-2026-submission)，并同步冻结于 Gitee 课程归档仓：[hust-software-engineering-2026](https://gitee.com/zhinengruanjiangongcheng/hust-software-engineering-2026)（日常产品研发不再推送 Gitee）。
- **早期历史分支**：2026-12-06 之前的开发历史归档于 `legacy/archive-20261206` 与 `legacy/main-before-20261206`。
