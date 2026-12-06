# AutoResearch 方法论地图 2026-06-16

## 核心结论

Karpathy 的 `autoresearch` 不是一个“大模型自动写论文”的系统，而是一个很纯粹的实验闭环：

```text
agent edits code
-> run bounded experiment
-> compare one clear metric
-> keep or discard
-> repeat
```

它的价值在于把 AI agent 从“会解释、会建议”推进到“能在一个可测环境里连续试错”。真正的关键不是 agent prompt 多聪明，而是：

- 有一个可修改对象。
- 有一个短周期实验环境。
- 有一个明确指标。
- 有保留/丢弃机制。
- 有日志和可回放轨迹。
- 人主要调整研究方向和约束，而不是每一步手工执行。

对 GetInformation 来说，最重要的迁移不是训练 LLM，而是把 collector、report、research invention、expert lens、skill factory 都变成可实验对象。

## 1. Karpathy Autoresearch

### 方法论

Karpathy 的 `autoresearch` repo 展示了一个极小实验系统：agent 可以修改训练代码，训练一个小模型若干分钟，读取 validation metric，如果改善就保留，否则回滚或继续尝试。

可抽象为：

```text
mutable program
-> bounded run
-> metric readout
-> keep/revert
-> next mutation
```

### 可迁移原则

- 不要让 agent 只写报告，要让它进入可测环境。
- 不要让评价依赖主观感觉，至少要有一个主指标。
- 不要让 agent 一次做大改动，短周期小实验更重要。
- 研究系统的“智能”来自 loop，而不是单次回答。

### 对 GetInformation 的启发

GetInformation 应把每个模块都定义成可优化对象：

```text
collector parser
report renderer
analysis rubric
expert lens selector
research invention lane
skill workflow
```

每个对象都要有：

```text
baseline metric
candidate mutation
guarded execution
metric comparison
keep/revert/proposal
```

## 2. OpenAI Harness Engineering

### 方法论

OpenAI 的 harness engineering 强调：agent 性能通常不只来自模型本身，而来自它所在的工程环境。repo-local instructions、evals、tools、artifacts、feedback loop 会决定 agent 能不能稳定完成复杂任务。

关键点：

- 把任务知识写成 agent-legible artifacts。
- 用 repo-local rules 和 tests 约束 agent。
- 用可检查的 outputs 替代“感觉不错”。
- 让系统能从失败中生成更好的 harness。

### 对 GetInformation 的启发

GetInformation 不应该依赖一个巨大的 prompt，而要依赖本地结构：

```text
AGENTS.md
skills/
contracts/
analysis_artifacts/
quality gates
acceptance scripts
runtime traces
```

这和当前系统方向一致：先保存证据和 artifact，再渲染报告。

## 3. Anthropic Agent Patterns

### 方法论

Anthropic 把 agent workflow 分为 prompt chaining、routing、parallelization、orchestrator-workers、evaluator-optimizer 等模式。对复杂研究任务最关键的是：

- orchestrator-workers：中心规划器拆任务，worker 执行专门任务。
- evaluator-optimizer：输出被评价，不合格就修正。
- routing：不同任务给不同模型或工具。
- context engineering：重点从写 prompt 转向给模型配置什么上下文。

### 对 GetInformation 的启发

GetInformation 的 deep research 不应该是一个模型一次写完，而应该是：

```text
shared context pack
-> orchestrator
-> specialist lanes
-> critic
-> repair dispatch
-> synthesis
```

这也解释为什么 subagent 不能独立乱跑：worker 必须共享 evidence ids、source chunks、rubric、non-goals。

## 4. AI Scientist / Agent Laboratory

### 方法论

Sakana AI 的 AI Scientist 和 Agent Laboratory 方向试图把研究流程自动化：

```text
idea generation
-> literature review
-> experiment design
-> code execution
-> result analysis
-> paper/report writing
```

这类系统比普通 summarizer 更接近“研究院”，因为它不止总结已有信息，还会提出假设并跑实验。

### 风险

- 容易生成表面合理但无意义的 research idea。
- 如果实验太弱，论文式输出会制造虚假进展感。
- 需要强 evaluator 和 human review。

### 对 GetInformation 的启发

我们的 `research_invention` 不应该只输出 hypothesis，而要强制输出：

```text
research_problem_reframe
novelty_gap_map
experiment_blueprints
implementation_architecture
failure_modes
falsification criteria
```

并把其中至少一部分编译成可执行 experiment。

## 5. SWE-agent / Coding Agent 方法论

### 方法论

SWE-agent、Aider、Devin 类系统的核心是让 agent 在真实 repo 里工作：

```text
inspect code
-> edit
-> run tests
-> inspect failure
-> patch again
```

它们的强处不是“知道答案”，而是能在反馈环境里迭代。

### 对 GetInformation 的启发

Collector autoresearch 和 report autoresearch 应采用类似软件工程 loop：

```text
choose weak module
-> generate patch proposal
-> run module-specific acceptance
-> compare metrics
-> keep/revert/proposal
```

例如：

```text
collector parser patch
-> fixture parse test
-> document chunk count / failure rate
-> decision
```

## 6. Reflexion / Self-Refine

### 方法论

Reflexion 和 Self-Refine 的共同思想是：模型先产出，再自评，再修正。不同于一次性 CoT，它保存或使用反馈来改进下一轮。

抽象为：

```text
draft
-> critique
-> revision
-> memory/reflection
-> next attempt
```

### 局限

如果 critique 没有外部证据或指标，它可能只是更流畅地重复错误。

### 对 GetInformation 的启发

AI critic 必须绑定：

```text
source evidence
document chunks
rubric
metrics
previous failures
```

否则它只是“文字质量 critic”，不是研究质量 critic。

## 7. Voyager / Open-ended Agents

### 方法论

Voyager 在 Minecraft 中展示 open-ended skill acquisition：

```text
explore
-> discover task
-> write skill/code
-> store skill
-> reuse skill
-> expand capability
```

它的重点不是固定 benchmark，而是持续扩展技能库。

### 对 GetInformation 的启发

我们的 skill factory 应该更像：

```text
repeated successful workflow
-> skill candidate
-> eval
-> proposal
-> active skill after approval
```

但还需要加上实验指标，否则 skill promotion 会偏主观。

## 8. DSPy

### 方法论

DSPy 把 prompt/program 变成可优化对象：你定义 module、metric、training examples，然后系统优化 prompt 或 pipeline。

核心思想：

```text
LM pipeline as program
metric-driven optimization
prompt/config not hand-written forever
```

### 对 GetInformation 的启发

Report autoresearch、expert lens autoresearch、research invention autoresearch 都可以借 DSPy 思路：

```text
renderer/rubric/prompt as mutable program
-> run fixture reports
-> score depth/topic alignment/specificity
-> accept or reject mutation
```

## 9. FunSearch / AlphaEvolve / Eureka

### 方法论

这些系统共同点是：LLM 负责生成候选程序或候选 reward，外部 evaluator 负责筛选。

```text
LLM proposes candidate
-> evaluator runs objective test
-> best candidates retained
-> next generation mutates from winners
```

关键不在于 LLM 自己判断自己，而在于外部可执行评价器。

### 对 GetInformation 的启发

GetInformation 的 autoresearch 也应该是 generate-and-test：

```text
candidate collector parser
candidate report prompt
candidate lens selector
candidate skill workflow
-> objective or semi-objective evaluation
-> keep/revert/proposal
```

## 10. Tree/Graph of Thoughts 和 Multi-agent Debate

### 方法论

ToT/GoT/Multi-agent Debate 的共同点是让模型探索多个路径，而不是只沿一个回答走到底。

适合：

- 复杂研究假设。
- 多路径实验设计。
- 不同学派冲突。
- 隐藏联系挖掘。

风险：

- 如果没有 evaluator，多 agent 可能只是多份相似废话。
- debate 的收益有时来自 ensemble/voting，不一定来自真正辩论。

### 对 GetInformation 的启发

Expert Lens RAG + Debate 必须防止“换帽子”：

```text
neutral baseline
-> multiple evidence-backed lenses
-> lens-specific output object
-> cross-lens debate
-> critic checks novelty/falsifiability/experiment specificity
```

## 11. 方法论总图

GetInformation 应采用以下统一架构：

```text
world evidence
-> source documents/chunks
-> signal/topic/graph
-> analysis artifact
-> research invention
-> experiment blueprint
-> guarded experiment run
-> metric evaluation
-> keep/revert/proposal
-> follow-up tasks
-> skill/source/report/lens evolution
```

## 12. 五类 AutoResearch 对象

### Collector AutoResearch

目标：

```text
source coverage higher
failure rate lower
document chunk quality higher
dedupe better
```

候选 mutation：

```text
parser patch
fallback order change
source registry addition
RSS/OG/fulltext extraction rule
rate-limit/backoff adjustment
```

指标：

```text
collector_success_rate
new_document_count
chunk_text_quality
duplicate_rate
source_health_delta
```

### Report AutoResearch

目标：

```text
deep card less shallow
topic mismatch lower
more concrete experiments
less dashboard metadata leakage
better Chinese/English structure
```

候选 mutation：

```text
renderer section change
rubric threshold change
prompt/context pack change
source citation policy change
```

指标：

```text
analysis_depth_score
topic_alignment_score
experiment_specificity_score
empty_phrase_rate
source_link_coverage
```

### Research Invention AutoResearch

目标：

```text
more falsifiable hypotheses
more executable experiment blueprints
better personal research fit
```

候选 mutation：

```text
lane prompt change
experiment compiler improvement
hypothesis ranking rule
method transfer template
```

指标：

```text
hypothesis_novelty_score
falsifiability_score
blueprint_executability_score
implementation_specificity_score
```

### Expert Lens AutoResearch

目标：

```text
lenses produce different research objects
not just different wording
more combined experiments
better blind spot discovery
```

候选 mutation：

```text
lens selector change
corpus retrieval config
cross-lens debate prompt
critic rubric
expert corpus expansion task
```

指标：

```text
lens_divergence_score
cross_lens_experiment_count
evidence_backed_lens_score
hat_swapping_penalty
```

### Skill Factory AutoResearch

目标：

```text
successful repeated workflows become reusable skills
skills improve future runs
bad skills do not activate
```

候选 mutation:

```text
skill draft
skill instruction patch
skill eval fixture
workflow routing rule
```

指标：

```text
workflow_success_rate
repair_reuse_score
skill_eval_pass_rate
manual_intervention_reduction
```

## 13. 当前 GetInformation 与目标差距

已经实现：

```text
generic experiment loop
guarded executor
result_evaluations
experiment_decisions
proposal artifacts
follow-up exploration tasks
report promotion gate
expert lens depth gate
skill factory proposal layer
```

仍需实现：

```text
metric registry
baseline store
domain-specific mutation generators
collector/report/research/lens/skill optimization contracts
patch bundle artifacts
domain-specific acceptance scripts
WebUI autoresearch dashboard
```

## 14. 推荐下一阶段

下一阶段应该叫：

```text
Domain AutoResearch Framework
```

任务顺序：

1. 建 `config/autoresearch-metrics.yaml`。
2. 建 `autoresearch_baselines` / `autoresearch_runs` / `autoresearch_mutations`。
3. 写 `autoresearch_task_recommender.py`。
4. 先做 Report AutoResearch，因为它最容易用现有 artifact 比较。
5. 再做 Collector AutoResearch，因为它需要 fixture 和 source health。
6. 再做 Research Invention AutoResearch，把蓝图补成可执行。
7. 再做 Expert Lens 和 Skill Factory。

## Sources

- Karpathy autoresearch: https://github.com/karpathy/autoresearch
- Karpathy Software Is Changing Again: https://www.youtube.com/watch?v=LCEmiRjPEtQ
- OpenAI Harness Engineering: https://openai.com/index/harness-engineering/
- Anthropic Building Effective Agents: https://www.anthropic.com/engineering/building-effective-agents
- Anthropic Effective Context Engineering: https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- The AI Scientist: https://sakana.ai/ai-scientist/
- SWE-agent: https://github.com/SWE-agent/SWE-agent
- Reflexion: https://arxiv.org/abs/2303.11366
- Self-Refine: https://arxiv.org/abs/2303.17651
- Voyager: https://arxiv.org/abs/2305.16291
- DSPy: https://arxiv.org/abs/2310.03714
- FunSearch: https://www.nature.com/articles/s41586-023-06924-6
- AlphaEvolve: https://deepmind.google/discover/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/
- Eureka: https://eureka-research.github.io/
- Tree of Thoughts: https://arxiv.org/abs/2305.10601
- Graph of Thoughts: https://arxiv.org/abs/2308.09687
- Multiagent Debate: https://arxiv.org/abs/2305.14325
