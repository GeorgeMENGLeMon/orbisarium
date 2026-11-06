# Orbisarium

**Make Possibility Visible.**

让世界的变化，成为个人能够理解、发现和探索的可能性。这是 Orbisarium 的长期愿景工作表达，当前从真实公开资料的采集与阅读开始建设。

## 为什么建设 Orbisarium

新的研究、产品、代码、观点和事件持续出现。它们分散在不同来源里，真正值得理解的联系往往跨越领域与时间。个人既需要知道发生了什么，也需要判断这些变化与已有知识、正在做的事和尚未解决的问题有什么关系。

Orbisarium 希望成为一个由人和 Agent 共同参与的个人智能研究所。你可以从关注一个人、机构、产品、开源项目、方法或事件开始，也可以从一个问题开始。系统围绕这些对象积累材料、版本和上下文，把日常阅读连接到持续调查。

例如，一个框架的新版本、一份硬件评测与你过去因资源不足而搁置的项目，可能共同提出一个值得重查的问题。系统应说明这些材料怎样相互补充或冲突，哪些条件已经改变，以及下一项检查能改变什么判断。联系、适用性和收益都需要各自的依据。

完整目标可以沿着这条路径理解。

**持续观察 → 阅读与对齐材料 → 融合信息并提出问题 → 深挖与反证 → 保留判断和未知项 → 随新证据继续修正。**

三项核心职责共同支撑这条路径。

- **持久研究状态**保存材料、证据、问题、解释、条件和修订，让后来的人或 Agent 能继续研究。
- **主动调查与发现**比较不同来源、新旧资料及个人进度，寻找值得进一步检查的矛盾、机制和机会。
- **反馈与修正**依据新证据和实际结果复查旧判断，评价调查方法及投入是否有用。

App 与 Agent 共用研究能力和持久资产。模型及执行器可以经适配更换，用户仍能阅读、回查和纠正自己的研究。AI／CS 是首轮重点，多领域融合、个人 Memory 和内置研究浏览器属于完整产品目标。

上述闭环尚需逐项实现与验证。当前能力和实测限制见[当前进度](docs/context/current-progress.md#current-state)。产品差异将通过证据回查、纠错、研究接续、有效发现与使用成本比较验证。

[阅读完整愿景与叙事](docs/context/getinformation-chat-handoff.md#vision-narrative) · [实体关注与来源组织](docs/context/getinformation-chat-handoff.md#entity-centered-following) · [主动研究的行为与验收](docs/context/getinformation-chat-handoff.md#inquiry-behavior) · [命名与工程兼容边界](docs/context/getinformation-chat-handoff.md#product-name)

## 从这里开始

### Quick Start：真实公开资料阅读版

使用本分支的干净 checkout、Python 3.11+（推荐 3.12）及 Node 22.12+ 的 22.x 或 24+。不需要模型密钥、Codex 登录、PostgreSQL 或云主机。在仓库根目录运行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
npm --prefix webui ci --ignore-scripts
npm --prefix webui run build
.venv/bin/python -m getinfo.core serve --collection --root "$HOME/Orbisarium-Public-Reading" --assets webui/dist --port 5196
```

浏览器打开 **http://127.0.0.1:5196/**。首次请用空目录，之后用同一路径恢复资料及批注；不要指定私人 Workbench 目录。首次自动执行一次有限的公开来源回填，以后只手动 Refresh；可取消，不会注册定时器。不同端口请重新加载页面获得本地写操作会话。开发时用 editable 安装（`pip install -e .`），后端保持上述启动命令，另开终端运行 `WORKBENCH_API_URL=http://127.0.0.1:5196 npm --prefix webui run dev`；构建版无需运行 Node 服务。

预设由 [public-presets.json](src/getinfo/workbench/public-presets.json) 定义；修改打包配置后重装，已有工作区的启停选择以 Sources 为准。首次串行请求，每预设最多 25 条发现、3 篇 HTML 正文尝试；仅处理近 14 天或待核日期，不把摘要、受限页和日期不明的旧文充作最近全文。原文 URL、已存版本和当前阅读上下文共用文章入口。Reader 不执行原站脚本；当前打开原站走普通浏览器，不是内置登录浏览器。

**故障定位：**端口被占用可换 `--port`；缺少静态资源请先 build；查看 Sources 的发现状态和条目正文状态。默认网络使用 DNS 固定与已配置的本机代理。只有在明确相信本机回环 HTTPS 代理、且它需要按域名 CONNECT 时，才在启动前设置 `GETINFO_COLLECTION_PROXY_DNS=1`：它允许固定的公开出版方主机由该代理解析，仍验证 HTTPS、robots、域名与跳转；不适用于任意手动 URL，也不应在 HTTP 拒绝后自动切换线路。用 `ORBISARIUM_REQUEST_BUDGET=20` 可调低单次顶层请求预算（默认 80，包括 robots；每次传输另有重定向上限）。取消或中断后，已有正文仍可读；下次重试须手动触发。

| 你想知道什么 | 固定入口 |
| --- | --- |
| 现在能做什么、还缺什么、下一步是什么？ | [当前进度](docs/context/current-progress.md#current-state) |
| 需求、模块、数据流和 Agent 怎样连接？ | [系统地图](docs/context/getinformation-system-map.md#current-map) |
| 完整规格、实现依据、复现与 Agent 接手？ | [项目主规格与交接](docs/context/getinformation-chat-handoff.md#master-start) |
| 怎样安装和使用现有工作台？ | [Lean 本地运行说明](docs/context/lean-core-v0.1.md#reproduce) · [阅读与操作指南](webui/README.md) |

**当前定位：本地阅读与查证工作台，加上有限验证的研究能力；尚不是稳定的全自动研究系统。**
默认安装用于阅读已有材料、批注、查看已保存调查和导出交接，不启用新的原生 Agent 执行。
新调查、持续追踪、自动日报及部署的状态，以进度页为准；不会因打开文档而启用。

## 三个入口怎样分工

- **首页**提供简短产品叙事、启动方法与文档导航，详细规格和实测记录由对应文档维护。
- **进度页**维护实现基线、能力与限制，明确区分当前状态、建议和历史验证。
- **系统地图**解释现有需求、架构与数据流；实现状态回到进度页查看，不另立一套进度。

2026-11-06：产品叙事与详细规格已连接；真实阅读版的实测范围见上方 Quick Start 和当前进度。
当前代码、已批准契约、视觉规范及明确决策优先；旧报告中的“当前”“下一步”只适用于其记录日期。

## 按需深入

- 查工程依据：[来源索引](docs/context/getinformation-source-index.md)。专题报告是有日期的记录，不必逐篇读完才能理解项目。
- 查正式语义与界面依据：[领域契约](docs/architecture/research-intelligence-model-v0.1.md) · [UI 读取契约](docs/contracts/ui-read-model-v0.1.md) · [Approved Figma 规则](docs/architecture/figma-visual-source-of-truth.md)。
- 查研究材料：[研究参考库](docs/research/README.md) · [人物与 Lab 来源地图](docs/research/source-atlas/README.md)。它们不是产品进度表。
- 查过去尝试：[历史经验](docs/history/getinformation-attempts-and-lessons.md)。仅按问题查阅，不作为默认开发指令或 Agent 全文上下文。

主工程以私有 GitHub 为主；Gitee 已有独立合成阅读版。课程分支只接收审查通过的公开核心、预设和测试，默认仍离线。
课程报告、团队分工由课程工作区维护，不自动改写产品范围。私有研究、数据库、密钥与原始轨迹不随源码同步。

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
