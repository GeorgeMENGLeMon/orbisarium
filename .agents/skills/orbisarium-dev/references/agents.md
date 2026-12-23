# Agent、Tools 与编排

## 先按责任选入口

| 任务 | 已有路径 | 本轮判断 |
| --- | --- | --- |
| 帮用户开发、查文档、审 PR | 本会话 Codex、项目 Skill、GitHub、Context7、OpenAI Developers、Figma | 可以直接协作。将来需由工程脚本触发独立代码任务时再看 [Codex SDK](https://developers.openai.com/codex/sdk/)。开发凭据和个人文档不交给产品 Agent。 |
| 当前工作台受控问答 | `orbi-run` → `workbench/demo_launcher.py` → `workspace_reading_stream.py` 或 `demo_reading_stream.py` → `agent_runtime.py` | OpenAIAgentsApiRuntime 通过 HTTP 调用 [Agents API](https://developers.openai.com/api/docs/guides/agents-api/overview)。核对了模拟协议和清理，未做本次线上调用。 |
| 实验 Agent 自主选择工具 | `ai_tools/sdk_agent.py` → `ai_tools/research.py` 的 ResearchTools → `application/research.py` | 单独进程里的 [Agents SDK](https://github.com/openai/openai-agents-python/tree/main/examples/agent_patterns) 实验。脚本模型能调用实际研究工具、保存提案并审计，尚未接入默认工作台。 |
| 研究任务的边界、演进和停止 | `investigation/loop.py`、`harness/orchestrator.py`、`harness/invocation_journal.py` | 先对照任务契约、回执、取消和失败恢复。不要因类已存在就启动旧实验流水线。 |
| 其他 API 路径 | `workbench/app.py`、`reading_stream_agent.py`、`reading_agent_budget.py` | 另有 Responses 请求路径。需要应用完全控制单次工具循环时对照 [function calling](https://developers.openai.com/api/docs/guides/function-calling/)，不要把两个入口的授权与账本混用。 |

Python 相对路径均以 `app/src/getinfo/` 为根。需要查旧实验时看 `app/docs/context/application-tool-foundation-v0.1/README.md` 和 `app/tests/test_research_agent_sdk.py`。Cloud #28–29 的 Geo 另核对 [公开材料与审核路由](https://github.com/GeorgeMENGLeMon/orbisarium/blob/712fae5/app/src/getinfo/collector_v2/geo_routes.py)。该版本按去空白后的问题文本串联修订，改写问题可能使链断开。

## 现有六个阅读工具

入口为 `workbench/agent_tools.py` 的 AgentToolHarness。invoke 默认允许注册表内全部工具，面向模型的调用应显式传本任务白名单。以下为源码能力与接入建议，ToolSpec 列表不等同于外部授权。

| 名称 | 作用 | 外部模型边界 |
| --- | --- | --- |
| search_local_library | 关键词、发布日期、候选歧义 | 在检索前限制到已授权的公开版本集合。普通本地检索可搜出私人条目，不能直接转发结果。 |
| read_exact_section | 按版本定位片段 | 仅返回授权版本和有界片段，核对指纹。 |
| verify_quote_in_version | 核对原句和位置 | 定位成功只能支持原文存在，事实真伪和独立性另审。 |
| inspect_entity_neighborhood | 一跳实体与证据关系 | 过滤节点、边、标签及计数中的私人信息，先留作本地工具。 |
| score_signal_value | 解释五维选读分数 | 可能涉及笔记、收藏和关注偏好，先留本地。 |
| build_dual_source_extract | 保存双文摘录 | 会落盘，即使 mutates_facts=false 也有副作用。显式触发，保留 modelUsed=false。 |

## 建议先做一个离线工具回合

用一条合成公开材料、一个旧版本和一条私有哨兵测试。第一轮只开放 read_exact_section 与 verify_quote_in_version，输入由用户先选定。待公开集合过滤通过，再增加检索。

1. 应用生成任务范围，绑定 itemId、versionId、指纹、允许工具、最大轮数和成本。用现有预检和账本检查待核销、预算及授权。密钥、私人材料和未经许可的用户历史不进入请求。
2. 模型请求工具时，仅解析已声明的结构化参数。应用按该任务授权再次核对工具、数据和版本，再调用 harness。以会话、turn_id、call_id 关联回执，拒绝越权、重复执行和跨任务结果。返回给模型前再次检查输出范围。参阅 [Agents API 工具回合](https://developers.openai.com/api/training/agents-api/3-send-tasks-and-handle-tool-calls)。
3. 现有 run_prompt 只轮询 queued、in_progress、running，最终接受 idle 或 completed。遇到 requires_action 会按失败处理。对照模拟 HTTP 补这一段，先验证同一调用结果能正确回填。若采用 SDK，在独立进程中复用相同授权契约。两个调度器不要同时驱动同一任务。
4. 验收正常回合、私有拒绝且无外发、过期 409、重复 call_id、未知工具、超时、取消和预算锁定。结果不明时保留 pending，不能自动重发付费创建请求。把证据与未决问题保存为草案，人工复核后追加判断。
5. 用“论文与报道是否独立”验证回答能区分论文、转述、反证和推断。可先比较单 Agent 和确定性取材。只有额外角色在相同预算下能发现更多有效反例时，再分调查与复核角色。

## 付费与数据边界

- [OpenAI API 与 ChatGPT 分开计费](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform)。如后续授权真实试验，通过服务端 OPENAI_API_KEY 接入，已有配置支持私有 app/.env.local。只有选用[保存的 Agent 配置](https://developers.openai.com/api/docs/guides/agents-api/configuration)才需要对应 ORBISARIUM_AGENT_ID。当前适配器也支持内联配置。不要把密钥写进前端、聊天、Skill、测试或 Git。[密钥建议](https://help.openai.com/en/articles/5112595-best-practices-for-api-key-safety)
- [environment=none](https://developers.openai.com/api/docs/guides/agents-api/architecture) 仍可涉及远端 MCP。真实试验前核对保存配置里的工具与连接器。最小试验优先显式内联、无远端工具，关闭非必要的 [SDK 追踪](https://openai.github.io/openai-agents-python/tracing/)，审计留在应用。
- 本地 FailClosedBudgetGuard 用固定估算预留，confirm 清除 pending。这个计数无法证明实际供应商费用上限。开放多轮以前核对每次可能产生费用的继续请求、用量回执与对账，明确总限额、输入材料和停止条件。
