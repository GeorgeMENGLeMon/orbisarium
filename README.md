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

## 快速启动

### 1. 运行离线课程 Demo（`demo/`，零配置、无需模型密钥）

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

打开 `http://127.0.0.1:5193`，详细使用与测试说明见 [demo/README.md](demo/README.md)。

### 2. 运行主工程与受控 Agents API 演示（`app/`）

主工程提供一套**单命令可启动的完整工作台与可插拔 Agent 演示**（内置报告第 2 章 Azure Cobalt 200 + OpenAI 值班案例 + FlashAttention-2 对照材料，无密钥自动降级为离线本地摘录；配置限额 `.env.local` 后可显式勾选外发至 OpenAI Agents API）：

```bash
cd app
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
# 无密钥直接离线启动；若需启用 OpenAI Agents API，参考 .env.example 创建 chmod 600 的 .env.local
.venv/bin/python scripts/run_orbisarium_demo.py --port 5260
```

打开 `http://127.0.0.1:5260/`（若本机需代理访问 OpenAI，可追加 `--proxy http://127.0.0.1:7892`）。其他高级入口（公开来源收集模式 `getinfo.core serve --collection` 与隔离阅读流 Demo `scripts/serve_reading_stream.py`）见 [app/README.md](app/README.md)。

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
