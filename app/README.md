# Orbisarium

完整愿景与设计见 [Orbisarium 主文档](../Orbisarium.md)。日常使用从[仓库首页](../README.md)的 `./orbi-run` 开始。接手开发时先读[根目录交接](../HANDOFF.md)、[应用约定](AGENTS.md)和[工程现状](docs/context/getinformation-chat-handoff.md#book-current-state)。

## Make Possibility Visible.

**让世界的变化，成为每个人能够发现、理解和探索的可能性。**

世界从未如此快速地创造新知识。

每一天，新的科学发现、技术突破、经济变化和思想不断出现。它们改变着已有的规则，打破旧的限制，也在创造此前不存在的机会。

然而，真正重要的变化往往不是孤立发生的。

它可能隐藏在几篇看似无关的论文之间，存在于一个技术突破与另一个领域长期未解的难题之间，或来自一项新能力与不断变化的现实条件的结合。

我们拥有前所未有的信息，却仍然难以看清这些联系。

我们能够知道今天发生了什么，却未必能够理解它意味着什么，更难发现它将使什么成为可能。

**Orbisarium 希望改变这一点。**

我们希望建立一种持续演化的个人智能：它不仅观察世界，还主动探索世界。

它能够跨越领域、来源和时间，将分散的信息连接起来，追问事件背后的机制，检验看似理所当然的解释，并发现那些尚未得到充分关注的联系、问题和机会。

它不只是回答你已经想到的问题，还要帮助你发现原本不知道应该提出的问题。

它不会在一份报告结束后遗忘研究。每一个值得探索的想法，都可以在未来的新证据、新技术和新条件中被重新审视。

它不仅告诉你一个可能的未来，还帮助你理解这个未来依赖什么、怎样验证、为什么值得尝试。

我们相信，**探索未来的能力，不应该只属于拥有庞大研究团队、数据资源与资本的少数机构。**

在智能不断发展的时代，每个人都应该有机会拥有自己的世界观察站、长期研究伙伴和探索未知的能力。

从理解当下，到连接知识；从发现可能，到检验未来。

**Orbisarium — Make Possibility Visible.**

---

**Mission · 我们的使命**

让持续理解世界、发现潜在联系与探索未来机会的能力，惠及每一个充满好奇心的人。

**Vision · 我们的愿景**

构建人人能够使用、能够持续学习和修正判断的个人世界智能，让知识不再只是被获取，而是不断转化为新的理解、发现和创造。

**What We Build · 我们正在建设的产品**

一个主动观察世界、可靠保存证据、发现潜在联系、持续推进研究并帮助用户探索未来可能性的个人智能系统。

[阅读完整愿景与叙事](docs/context/getinformation-chat-handoff.md#vision-narrative) · [实体关注与来源组织](docs/context/getinformation-chat-handoff.md#entity-centered-following) · [主动研究的行为与验收](docs/context/getinformation-chat-handoff.md#inquiry-behavior) · [命名与工程兼容边界](docs/context/getinformation-chat-handoff.md#product-name)

## 从这里开始

### Quick Start：真实公开资料阅读版

使用干净的 checkout、Python 3.11+（推荐 3.12）及 Node 22.12+ 的 22.x 或 24+。不需要模型密钥、Codex 登录、PostgreSQL 或云主机。先从仓库根目录进入 `app/`，本页后续开发命令均在该目录运行。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
npm --prefix webui ci --ignore-scripts
npm --prefix webui run build
.venv/bin/python -m getinfo.core serve --collection --root "$HOME/Orbisarium-Public-Reading" --assets webui/dist --port 5196
```

浏览器打开 **http://127.0.0.1:5196/**。首次请用空目录，之后用同一路径恢复资料及批注；不要指定私人 Workbench 目录。首次自动执行一次有限的公开来源回填，以后只手动 Refresh；可取消，不会注册定时器。不同端口请重新加载页面获得本地写操作会话。开发时用 editable 安装（`pip install -e .`），后端保持上述启动命令，另开终端运行 `WORKBENCH_API_URL=http://127.0.0.1:5196 npm --prefix webui run dev`；构建版无需运行 Node 服务。

### 最新隔离阅读 Demo

上面的公开阅读版和本地隔离 Demo 是不同入口。后者包含阅读流、Library 和 Ion 的原型。先完成上面的 Python 和 Node 依赖安装，并安装 [Pandoc](https://pandoc.org/installing.html)。在 `app/` 下运行以下命令。

```bash
.venv/bin/python scripts/prepare_stream_demo.py
.venv/bin/python scripts/serve_reading_stream.py --build --public-copy --port 5258
```

打开 **http://127.0.0.1:5258/**。首次准备会获取指定的公开原文，依赖来源可访问且页面结构未变；保存的原文和独立数据库位于本机用户目录，不随仓库分发。默认不启用付费模型；Ion 的模型运行需要另外配置，不能把 `.env.local` 提交到 Git。预览、数据范围和其他选项见 [WebUI 说明](webui/README.md)。

预设由 [public-presets.json](src/getinfo/workbench/public-presets.json) 定义；修改打包配置后重装，已有工作区的启停选择以 Sources 为准。首次串行请求，每预设最多 25 条发现、3 篇 HTML 正文尝试；仅处理近 14 天或待核日期，不把摘要、受限页和日期不明的旧文充作最近全文。原文 URL、已存版本和当前阅读上下文共用文章入口。Reader 不执行原站脚本；当前打开原站走普通浏览器，不是内置登录浏览器。

**故障定位：**端口被占用可换 `--port`；缺少静态资源请先 build；查看 Sources 的发现状态和条目正文状态。默认网络使用 DNS 固定与已配置的本机代理。只有在明确相信本机回环 HTTPS 代理、且它需要按域名 CONNECT 时，才在启动前设置 `GETINFO_COLLECTION_PROXY_DNS=1`：它允许固定的公开出版方主机由该代理解析，仍验证 HTTPS、robots、域名与跳转；不适用于任意手动 URL，也不应在 HTTP 拒绝后自动切换线路。用 `ORBISARIUM_REQUEST_BUDGET=20` 可调低单次顶层请求预算（默认 80，包括 robots；每次传输另有重定向上限）。取消或中断后，已有正文仍可读；下次重试须手动触发。

| 你想知道什么 | 固定入口 |
| --- | --- |
| 现在能做什么、还缺什么、下一步是什么？ | [当前进度](docs/context/current-progress.md#current-state) |
| 需求、模块、数据流和 Agent 怎样连接？ | [系统地图](docs/context/getinformation-system-map.md#current-map) |
| 完整愿景、需求与系统设计？ | [Orbisarium](../Orbisarium.md) · [实现与接手记录](docs/context/getinformation-chat-handoff.md#master-start) |
| 怎样安装和使用现有工作台？ | [Lean 本地运行说明](docs/context/lean-core-v0.1.md#reproduce) · [阅读与操作指南](webui/README.md) |

**当前定位：本地阅读与查证工作台，加上有限验证的研究能力；尚不是稳定的全自动研究系统。**
默认安装用于阅读已有材料、批注、查看已保存调查和导出交接，不启用新的原生 Agent 执行。
新调查、持续追踪、自动日报及部署的状态，以进度页为准；不会因打开文档而启用。

## 主文档与工程记录

- **[Orbisarium](../Orbisarium.md)** 是项目愿景、需求和系统设计的主文档。
- **当前进度与系统速览**及[实现与接手记录](docs/context/getinformation-chat-handoff.md#master-start)保留工程事实和各项验收的具体依据；原型状态以相应日期的记录为准。
- **首页**保留介绍和 Quick Start；专题文件是书中对应章节的展开，来源与历史证据继续保留。

2026-11-06：产品叙事与详细规格已连接；真实阅读版的实测范围见上方 Quick Start 和当前进度。
当前代码、已批准契约、视觉规范及明确决策优先；旧报告中的“当前”“下一步”只适用于其记录日期。

## 按需深入

- 查工程依据：[来源索引](docs/context/getinformation-source-index.md)。专题报告是有日期的记录，不必逐篇读完才能理解项目。
- 查正式语义与界面依据：[领域契约](docs/architecture/research-intelligence-model-v0.1.md) · [UI 读取契约](docs/contracts/ui-read-model-v0.1.md) · [Approved Figma 规则](docs/architecture/figma-visual-source-of-truth.md)。
- 查研究材料：[研究参考库](docs/research/README.md) · [人物与 Lab 来源地图](docs/research/source-atlas/README.md)。它们不是产品进度表。
- 查过去尝试：[历史经验](docs/history/getinformation-attempts-and-lessons.md)。仅按问题查阅，不作为默认开发指令或 Agent 全文上下文。

公开的 GitHub 主仓库维护产品代码和文档。[课程交付](../HANDOFF.md)已冻结在 `swe-2026-submission` 标签与 Gitee 课程归档。私有研究、数据库、密钥与原始轨迹留在本机。

<details>
<summary>历史参考：2026-10-16 首页与运行说明原文</summary>

以下原文完整保留。安装与命令仍须核对上方现行运行指南；其中的状态不代表 2026-10-30 新验收。

# GetInformation

An independent, local, agent-native research intelligence workbench.

**Observe developments → read exact sources → connect existing knowledge → question
and investigate → preserve evidence-backed drafts and opportunity candidates.**
Codex is a replaceable investigator, not the owner of the Library. Deep learning
and actual GPU/code experiments belong in ChatGPT/Codex and external workspaces.

## Start Here

- [Current verified progress, branch and PR](docs/context/current-progress.md)
- [Lean Core installation, footprint and acceptance](docs/context/lean-core-v0.1.md)
- [Workbench user guide](webui/README.md)
- [Product and engineering knowledge](docs/context/legacy-recovery/architecture-decisions.md)
- [Research reading library](docs/research/README.md) and [people/Lab source atlas](docs/research/source-atlas/README.md)

## Local Product

The existing Figma-derived Stream, Library, Reader and Context provide search,
source/evidence navigation, version-bound highlights/notes, saved reading state
and manual public-HTML intake. SQLite and immutable document objects stay local.
Explicit ResearchTools and reviewable proposals connect investigation results;
source-page changes never directly become canonical facts.

The clean V0.1 bundle runs installed code and built assets outside the source
checkout. Node, old artifacts, VPS services and database servers are not needed
to serve it. Its default is **saved research + safe handoff, no native execution**:

```bash
# Development setup/build, once:
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
npm --prefix webui ci
npm --prefix webui run build

# Choose a fresh destination. --clone-from is optional, explicit, local-only.
.venv/bin/python scripts/install_lean_core.py \
  --destination "$HOME/.local/share/getinformation/lean-v01" \
  --clone-from /path/to/verified-workspace --with-worker

"$HOME/.local/share/getinformation/lean-v01/backend/bin/python" -m getinfo.core serve \
  --root "$HOME/.local/share/getinformation/lean-v01/state" \
  --assets "$HOME/.local/share/getinformation/lean-v01/ui" --port 5181
```

Do not point acceptance at the protected original Workbench. The optional isolated
worker installation does not enable execution. Native scope/history gates remain;
moving directories requires safe handoff, not bypassing those gates. PDF parsing
and image-processing dependencies are opt-in `documents` / `media` extras.

For ordinary developer mode and explicitly approved investigations, the existing
[`scripts/workbench.py`](scripts/workbench.py) remains supported. See the
[Agent-native guide](docs/context/agent-native-discovery-v0.1.md) before enabling
an investigator. A new login/model session is not required to read saved research.

## Code And Validation

| Ownership | Location |
| --- | --- |
| Presentation (Approved Figma unchanged) | `webui/` |
| Workbench and local source intake | `src/getinfo/workbench/` |
| Shared research services, tools and approval | `src/getinfo/application/`, `src/getinfo/ai_tools/` |
| Bounded Codex integration and continuity | `src/getinfo/discovery/` |
| Source versions and frozen read semantics | `src/getinfo/source_documents/`, `src/getinfo/research_slice/` |
| Current implementation context | `docs/context/current-progress.md` |

```bash
.venv/bin/python -m pytest
npm --prefix webui run check
```

SDK regression tests need their separate worker/Agents SDK environments; backend
FastAPI and MCP/SDK dependency sets must not be mixed. A passing deterministic
test is not a live model, publication, monitoring or scientific result.

## Boundaries And History

- No default schedules, broad crawl, autonomous canonical writes or experiments.
  The [Automation Registry](docs/operations/automation-registry.md) records owners;
  retained timer definitions are not enabled-state evidence.
- The Workbench-only API profile excludes old experiment/operations/agent-control
  routers. Explicit legacy tooling and its regression tests remain in Git; this is
  runtime retirement, not a claim that every legacy module can already be deleted.
- Historical [Azure exit](docs/operations/azure-exit-20260909.md),
  [recovery](docs/context/legacy-recovery/README.md) and deployment/contract code
  are reference-only, not the current quick start.
- Unique data still needs [independent recovery proof](docs/operations/runtime-retention.md).
  [Disposable test policy](docs/operations/disposable-test-retention-v0.1.md) was
  approved for one exact batch; [13,051 regenerated test files were removed](docs/operations/disposable-test-execution-v0.1.md).
  Unique historical/private data remains protected; future batches need approval.
- Credentials, auth, raw questions, databases, downloaded bodies, traces and
  private research remain local. Grounded and synthetic fixtures stay separate.
  No automatic main merge, cloud provisioning or paid model fallback.

</details>
