# Orbisarium 主工程（`app/`）

本目录包含 Orbisarium 后端（FastAPI + SQLite）、前端（React 19 + TypeScript + Vite）、研究资料库（`docs/research/`）与自动化测试（`tests/`）。

- **产品愿景与总规格**：[Orbisarium.md](../Orbisarium.md)
- **当前里程碑与实测基线**：[HANDOFF.md](../HANDOFF.md)
- **一页式开发者速查（源码地图、命令与回归红线）**：[docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md)
- **文档分层索引（现行文档 vs 历史归档）**：[docs/README.md](docs/README.md)
- **Agent 工程规范**：根目录 [AGENTS.md](../AGENTS.md) · 本目录 [AGENTS.md](AGENTS.md) · 前端 [webui/AGENTS.md](webui/AGENTS.md)

## 当前活跃模块

| 路径 | 职责 |
| --- | --- |
| `src/getinfo/workbench/workspace_reading_stream.py` | 真实个人工作库只读投影（SQLite `mode=ro`）+ 独立可写旁路 overlay、`privacy_scope="private"` 403 外发硬拦截、Source Atlas 合并与手动预设刷新。 |
| `src/getinfo/workbench/observatory.py` · `observatory_routes.py` | Observatory + Living Library 领域模型与 API：同名消歧、可解释关系边、渠道三态分离、离线建档草案（Draft → 人工审阅 → Overlay）、推荐阅读进度持久化、第一期观察简报读模型。 |
| `src/getinfo/workbench/demo_reading_stream.py` · `reading_library.py` | 7 篇隔离演示阅读流、可复现 RSS 回放与局部实体关系图。 |
| `src/getinfo/workbench/demo_launcher.py` | 统一入口 `create_workspace_app` / `create_demo_app`、同源会话鉴权与静态资源托管。 |
| `src/getinfo/workbench/reading_stream_agent.py` · `agent_runtime.py` | 受控工具白名单、失败关闭预算账本、本地双文摘录与可选 `OpenAIAgentsApiRuntime`。 |
| `webui/src/features/reading-stream/` | 阅读流、Living Library Dossier、Observatory 建档与简报、可拖拽实体图谱和分屏 Ion 前端源码（见 [webui/README.md](webui/README.md)）。 |
| `src/getinfo/workbench/demo_webui/` | 预编译的 `reading-stream.html` 及静态产物，由根目录 `../orbi-run` 直接托管，无需 Node 运行时。 |
| `docs/research/observatory/` · `docs/research/source-atlas/` | Observatory 研究交接包、第一期观察简报参考样本、脱敏公开工作库快照、100+ 机读信源与 11 篇人物/机构深研档案。 |

## 本地开发环境初始化

在仓库根目录执行（需要 Python 3.12 与 Node 22+）：

```bash
python3 -m venv app/.venv
app/.venv/bin/pip install -e "app[dev]"
npm --prefix app/webui ci
```

## 运行与验证

```bash
# 启动工作台（默认真实工作库只读投影；干净机器或加 --demo 进入 7 篇隔离演示）
./orbi-run
./orbi-run --demo --check

# 后端核心测试（零外网、零密钥）
app/.venv/bin/python -m pytest -v \
  app/tests/test_observatory_library.py \
  app/tests/test_workspace_reading_stream.py \
  app/tests/test_agent_runtime.py \
  app/tests/test_reading_graph_entities.py \
  app/tests/test_reading_stream_demo.py

# 文档与图源完整性校验
app/.venv/bin/python app/scripts/sync_reference_book.py --check
app/.venv/bin/python -m pytest -v app/tests/test_architecture_figures.py app/tests/test_source_atlas.py

# 前端类型检查、单测与预编译阅读台静态包
npm --prefix app/webui run typecheck
npm --prefix app/webui test
npm --prefix app/webui run build:reading-stream
```

### 公开资料独立阅读入口（`getinfo.core serve --collection`）

如需在不挂载个人工作库的情况下运行早期公开预设采集阅读模式，可执行：

```bash
npm --prefix app/webui run build
app/.venv/bin/python -m getinfo.core serve --collection \
  --root "$HOME/Orbisarium-Public-Reading" \
  --assets app/webui/dist --port 5196
```

预设源由 [public-presets.json](src/getinfo/workbench/public-presets.json) 定义，发现边界见 [docs/operations/public-preset-discovery.md](docs/operations/public-preset-discovery.md)。

## 深入文档入口

- **活跃架构与契约**：[阅读与证据架构](docs/architecture/reading-architecture.md) · [统一阅读集成说明](docs/architecture/integrated-reading-v0.1.md) · [领域契约](docs/architecture/research-intelligence-model-v0.1.md) · [UI 读取契约](docs/contracts/ui-read-model-v0.1.md) · [视觉规范基线](docs/architecture/figma-visual-source-of-truth.md)
- **研究资料与信源库**：[研究参考库](docs/research/README.md) · [Observatory 交接包](docs/research/observatory/README.md) · [Source Atlas](docs/research/source-atlas/README.md)
- **受保护历史参考书与归档**：[项目参考书](docs/context/getinformation-chat-handoff.md#master-start) · [历史归档索引](docs/archive/README.md) · [早期尝试与教训](docs/history/getinformation-attempts-and-lessons.md)
