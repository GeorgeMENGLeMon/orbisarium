# Corporate Lab Strategy Intelligence

Status: design expansion
Owner: GetInformation / Private Research OS
Purpose: turn public fragments into a strategic map of where the strongest AI labs are allocating resources, where bottlenecks are forming, and where early research/product opportunities may appear.

## Core Thesis

The most valuable signals are not isolated announcements. The real value is to infer:

- Where the strongest AI labs are putting resources.
- Which technical and organizational bottlenecks are becoming unavoidable.
- Which research directions are moving from paper to product.
- Which product updates reveal hidden engineering constraints.
- Which community issues and GitHub failures expose unsolved problems.
- Which directions may create early research, learning, competition, scholarship, startup, or personal project opportunities.

This module should become a first-class intelligence lane:

```text
official updates
-> product/runtime surface changes
-> technical blog / research blog
-> papers / author graph
-> GitHub issues / developer community
-> hiring / org changes / financial signals
-> cross-lab comparison
-> lab strategy inference
-> personal research opportunity
-> experiment / build tasks
```

The system must not treat "OpenAI released feature X" as a headline. It should ask:

```text
What bottleneck does this feature imply?
What did the lab choose to productize?
What research or infra problem must exist underneath?
Which other labs are moving in the same direction?
Which papers, people, repos, jobs, and customer bugs support this?
What can I learn, reproduce, or build from this?
```

## Why This Matters

Frontier AI labs and top university labs are not just news sources. They are directional sensors.

Their public traces reveal:

- Research taste: what they believe is worth solving.
- Resource allocation: which teams, products, and infra are funded.
- Failure modes: what breaks often enough to become a product feature or research paper.
- Platform strategy: where they want developers, researchers, enterprises, and students to build.
- Opportunity space: what is important enough to attract talent but still immature enough for outsiders to learn from or enter early.

For GetInformation, these signals directly feed:

- Daily heavy intelligence.
- Research brief.
- Expert lens RAG.
- Research invention.
- Experiment blueprints.
- Skill factory / harness evolution.
- StudyOS learning and project planning.

## First-Class Theme

Add this as a top-level theme:

```yaml
theme_id: corporate_lab_strategy
name: Corporate Lab Strategy / AI Research Direction
description: >
  Tracks frontier labs, large corporate research groups, top university labs,
  developer platforms, product surfaces, papers, people, finance, hiring,
  GitHub issues, and community feedback to infer where AI research and
  engineering are moving.
```

Recommended subthemes:

```text
agent_runtime_and_coding_agents
context_engineering_and_memory
model_reasoning_and_evals
ai_for_science_and_scientific_agents
world_models_spatial_intelligence_robotics
multimodal_generation_and_media_models
ai_infrastructure_and_inference_systems
developer_platforms_and_sdk_ecosystems
enterprise_ai_and_workflow_automation
alignment_interpretability_red_teaming
data_quality_synthetic_data_and_post_training
education_learning_and_research_workflows
ai_capex_compute_supply_and_cloud_strategy
open_models_and_model_distribution
security_privacy_governance_and_policy
human_ai_collaboration_and_hci
```

## Entity Types

Add or formalize these graph entities:

```text
Lab
ResearchGroup
Company
UniversityLab
ProductSurface
DeveloperPlatform
ModelFamily
RuntimeFeature
Paper
Researcher
Repo
Issue
Conference
Event
HiringSignal
EarningsSignal
CapexSignal
Partnership
Dataset
Benchmark
CommunityPainPoint
MethodPattern
ExperimentBlueprint
OpportunityVector
```

Important graph edges:

```text
lab_publishes_paper
lab_releases_model
lab_updates_runtime
lab_hires_for_area
researcher_authors_paper
researcher_posts_commentary
repo_implements_method
issue_exposes_bottleneck
product_feature_solves_bottleneck
paper_informs_product
product_generates_community_feedback
earnings_supports_capex
capex_supports_model_strategy
lab_competes_with_lab
university_lab_spins_out_startup
startup_adopts_lab_method
method_transfers_to_getinformation
```

## Core Questions

Every lab strategy analysis should answer these:

1. What changed?
2. What bottleneck does this change reveal?
3. What research direction does it suggest?
4. What product or platform strategy does it support?
5. What papers, researchers, repos, jobs, and community issues connect to it?
6. Is it a one-off release, or part of a repeated 30/90/150-day pattern?
7. Are other labs moving in the same direction?
8. What evidence supports the inference?
9. What is still unverified?
10. What can I learn, reproduce, benchmark, or build?

## Evidence Tiers

Use source trust layers. Do not merge them into one flat "source" field.

### Tier 1: Direct High-Trust Evidence

- Official research blog.
- Official engineering blog.
- Official release notes.
- Official docs / SDK changelog.
- Official paper / technical report.
- Official GitHub repo / release.
- Official conference talk / slides / video.
- Hiring page with role descriptions.
- Earnings call / annual report / investor presentation.

### Tier 2: Researcher-Owned Evidence

- Personal blog.
- X / LinkedIn / Mastodon posts by verified researchers.
- Google Scholar / Semantic Scholar profile.
- Personal GitHub.
- Course notes / GitBook / lecture materials.
- Interview / podcast if the researcher speaks directly.

### Tier 3: Community and Developer Evidence

- GitHub issues and discussions.
- Developer forum threads.
- Hacker News / Reddit / linux.do / V2EX discussion.
- Stack Overflow / Discord / community bug reports.
- User workaround posts.
- Benchmark reproductions.
- Independent repo implementations.

### Tier 4: Market / Finance / Organization Evidence

- Earnings call.
- Capex disclosure.
- Cloud revenue.
- AI infrastructure spend.
- Semiconductor supply chain.
- Partnerships.
- Hiring velocity.
- M&A / acquihire.
- Fundraising.
- Stock reaction with catalyst.
- Customer adoption.

### Tier 5: Weak / Early Signals

- Rumors.
- Viral X threads.
- Job postings without context.
- Marketing pages without technical detail.
- Unverified benchmark claims.
- Product demo without reproducibility.

Weak signals can generate exploration tasks. They must not become fact claims without stronger evidence.

## Priority Lab Universe

This list is intentionally broad. It should be treated as a living source universe, not a one-time fixed list.

### Frontier AI Labs and Model Companies

#### OpenAI

Track:

- Research page and papers.
- Product/release notes for ChatGPT, Codex, Agents, Responses API, Computer Use, Automations, Realtime, multimodal tools.
- OpenAI developer docs, Agents SDK, evals, cookbook, examples.
- Safety / preparedness / system cards.
- Researcher posts and talks.
- GitHub repos and issues.
- Hiring for infrastructure, post-training, agents, evals, safety, robotics, AI for Science.
- Partnerships with Microsoft, enterprise, education, and government.

Strategic questions:

- Is OpenAI moving from chat assistant to outcome-bound runtime worker?
- Which Codex / Agents / Computer Use features reveal long-horizon agent bottlenecks?
- Which new API primitives become reusable harness components?
- Which features should GetInformation copy into contracts, traces, skills, hooks, or self-evolution?

Sources:

- https://openai.com/research/
- https://developers.openai.com/
- https://help.openai.com/en/articles/6825453-chatgpt-release-notes
- https://github.com/openai

#### Anthropic

Track:

- Research teams: Alignment, Interpretability, Societal Impacts, Frontier Red Team, Economic Research.
- Claude Code, Claude Skills, MCP, hooks, subagents, context engineering, Claude for Chrome, Claude enterprise.
- Engineering blog and agent patterns.
- Research papers around interpretability, agentic misalignment, bio/chemistry agents, cyber red teaming, coding productivity, economic impact.
- Community feedback around Claude Code and MCP.

Strategic questions:

- Is Anthropic turning safety research into product constraints and enterprise runtime design?
- How do Claude Code hooks, skills, and context engineering map into GetInformation's harness?
- Does Anthropic emphasize human-compatible agent control more than raw automation?

Sources:

- https://www.anthropic.com/research
- https://www.anthropic.com/engineering
- https://docs.anthropic.com/
- https://modelcontextprotocol.io/

#### Google DeepMind / Google AI / Google Research

Track:

- Gemini family, Gemma, Veo, Imagen, Lyria, Genie, Gemini Robotics.
- AI for Science: AlphaFold, AlphaGenome, WeatherNext, AlphaEarth, AlphaEvolve, co-scientist.
- Google Antigravity / Gemini CLI / AI Studio / Vertex AI.
- Safety and multi-agent AI safety research.
- Publications, blog, developer docs, Google Labs experiments.
- National partnerships and education initiatives.

Strategic questions:

- Is Google moving from language model to world model / robotics / science engine?
- Which Gemini product updates reveal multimodal agent runtime priorities?
- Which science products show that AI for Science is being operationalized?
- How does Google's developer platform compare with OpenAI and Anthropic?

Sources:

- https://deepmind.google/blog/
- https://research.google/
- https://ai.google.dev/
- https://cloud.google.com/vertex-ai

#### Meta AI / FAIR

Track:

- Llama, open models, open tooling, multimodal models.
- FAIR research, embodied AI, computer vision, speech, translation, recommendation, infra.
- PyTorch ecosystem.
- AI Studio, agents, glasses/wearables, Reality Labs connection.
- Open-source releases and GitHub issues.

Strategic questions:

- What does Meta choose to open-source, and why?
- Are open models a distribution strategy, infrastructure strategy, or research talent strategy?
- How do PyTorch and open infra accelerate external reproduction?
- Which research areas are tied to social, recommendation, AR/VR, or device surfaces?

Sources:

- https://ai.meta.com/research/
- https://ai.meta.com/blog/
- https://github.com/facebookresearch
- https://github.com/pytorch

#### Microsoft / Microsoft Research / Microsoft AI

Track:

- Microsoft Research global labs and AI research area.
- Microsoft Research Asia.
- Copilot, GitHub Copilot, Azure AI Foundry, Microsoft 365 Copilot, Windows AI, Semantic Kernel.
- AI for Science, AI Frontiers, Health Futures, AI Economy Institute.
- Azure infrastructure, model hosting, enterprise deployment.
- GitHub issues for Copilot, VS Code, Semantic Kernel, AutoGen, PromptFlow.
- Earnings calls and AI capex.

Strategic questions:

- How is Microsoft converting research into enterprise surfaces?
- What role does Azure play in model distribution and compute monetization?
- Which MSR directions are upstream of Copilot / GitHub / M365 / Azure?
- Is Microsoft a frontier lab, platform distributor, enterprise workflow owner, or all three?
- How does MSRA's work in foundation systems, low-bit models, HCI, industry RAG, finance simulation, spatial intelligence, and speech expose regional research priorities?

Sources:

- https://www.microsoft.com/en-us/research/research-area/artificial-intelligence/
- https://www.microsoft.com/en-us/research/lab/microsoft-research-asia/
- https://github.com/microsoft
- https://github.com/microsoft/autogen
- https://github.com/microsoft/semantic-kernel
- https://learn.microsoft.com/en-us/azure/ai-foundry/

#### xAI

Track:

- Grok models and API.
- X platform integration.
- Realtime information retrieval and agent behavior.
- Colossus / compute buildout.
- Researcher posts and engineering hiring.
- Benchmarks and model cards if available.

Strategic questions:

- Is xAI's advantage model quality, realtime social data, infrastructure speed, or distribution through X?
- How does X data affect research, retrieval, and agent behavior?
- Are there useful public signals despite limited formal research publications?

Sources:

- https://x.ai/
- https://docs.x.ai/
- https://github.com/xai-org

#### Mistral AI

Track:

- Open-weight and commercial models.
- Le Chat, agents, developer platform.
- Enterprise/on-prem European AI strategy.
- Papers, evals, model cards.
- Partnerships and cloud distribution.

Strategic questions:

- How does Mistral balance open models and enterprise monetization?
- Is the strategic wedge sovereignty, efficiency, deployment control, or developer ergonomics?

Sources:

- https://mistral.ai/news/
- https://docs.mistral.ai/
- https://github.com/mistralai

#### Cohere / AI21 / Perplexity / Character / Inflection / Adept lineage

Track:

- Enterprise retrieval and command models.
- Search-answer interfaces.
- Agent workflows.
- Product-market pivots.
- Customer case studies.
- Hiring and partnerships.

Strategic questions:

- Which companies find durable enterprise niches?
- Which research directions survive product pressure?
- Which ideas fail to become products, and why?

### AI Infrastructure and Hardware Companies

#### NVIDIA

Track:

- NVIDIA Research.
- Technical blog.
- CUDA, TensorRT, Triton, NIM, NeMo, Omniverse, robotics, physical AI.
- GPU roadmaps, networking, DGX, AI factories.
- GTC talks.
- Developer issues and model optimization libraries.
- Earnings / datacenter revenue / capex signals from customers.

Strategic questions:

- Which AI workloads are forcing new hardware/software co-design?
- Are bottlenecks shifting from training to inference, memory bandwidth, networking, serving, or developer tooling?
- Which NVIDIA software layers become de facto standards?

Sources:

- https://research.nvidia.com/
- https://developer.nvidia.com/blog/
- https://github.com/NVIDIA

#### AMD / Intel / Qualcomm / Apple Silicon

Track:

- AI accelerator strategy.
- Compiler stack.
- Edge inference.
- NPUs and local models.
- Developer tooling.
- Benchmark claims and real adoption.

Strategic questions:

- Does inference decentralize to edge devices?
- Which local model workloads become practical?
- Which toolchains matter for student/researcher projects?

#### TSMC / ASML / Broadcom / Marvell / Supermicro / CoreWeave / Oracle

Track:

- AI supply chain.
- Datacenter capex.
- Networking, optics, custom silicon.
- Cloud GPU capacity.
- Earnings calls and backlog.

Strategic questions:

- Are model labs bottlenecked by chips, power, datacenter construction, networking, or capital cost?
- Which financial indicators validate or contradict AI lab strategy claims?

### University Labs and Academic Centers

These sources matter because they often reveal the next research direction before it becomes a product.

#### MIT CSAIL / MIT EECS / Schwarzman College of Computing

Track:

- CSAIL research areas: AI/ML, robotics, systems, theory, language, graphics/vision, computational biology.
- MIT EECS AI and ML research.
- MIT news, seminar talks, course notes, GitHub repos.
- Faculty labs in robotics, systems, ML theory, HCI, security.

Strategic questions:

- Which academic methods are becoming practical systems?
- Which areas combine theory, systems, robotics, and ML?
- Which courses and lab notes should become StudyOS learning paths?

Sources:

- https://www.csail.mit.edu/research
- https://www.csail.mit.edu/research/machine-learning
- https://www.eecs.mit.edu/research/explore-all-research-areas/artificial-intelligence-and-machine-learning/

#### CMU School of Computer Science

Track:

- Machine Learning Department.
- Language Technologies Institute.
- Robotics Institute.
- Human-Computer Interaction Institute.
- Software and Societal Systems.
- AI at CMU.
- Simon Initiative / educational AI.
- Industry partnerships and physical AI.

Strategic questions:

- Which AI directions are tied to robotics, language, human systems, and education?
- Which CMU projects move from research into deployable systems?
- How do CMU's prototype-driven and applied research patterns differ from MIT/Stanford/Berkeley?

Sources:

- https://ai.cmu.edu/
- https://ai.cmu.edu/research-and-policy-impact
- https://ml.cmu.edu/research/index
- https://www.lti.cs.cmu.edu/
- https://www.ri.cmu.edu/
- https://www.hcii.cmu.edu/

#### Stanford SAIL / HAI / NLP / CRFM / Vision / Robotics

Track:

- Stanford AI Lab.
- Stanford HAI research and AI Index.
- CRFM foundation model ecosystem.
- NLP, Vision, Robotics, Medicine, HCI.
- Fei-Fei Li / World Labs / spatial intelligence links.
- Course notes and seminars.

Strategic questions:

- Which research directions become startup theses?
- How does Stanford combine AI research, policy, medicine, education, and entrepreneurship?
- Which HAI / AI Index metrics help calibrate industry claims?

Sources:

- https://ai.stanford.edu/
- https://hai.stanford.edu/research
- https://hai.stanford.edu/ai-index
- https://crfm.stanford.edu/

#### UC Berkeley BAIR / Sky Computing / RISELab lineage

Track:

- BAIR blog.
- SkyPilot / Sky Computing.
- LLM agents, robotics, RL, systems, security.
- Berkeley AI Research people and spinouts.

Strategic questions:

- Which open research prototypes become infrastructure primitives?
- Which agent and systems ideas become reproducible open-source tools?

Sources:

- https://bair.berkeley.edu/blog/
- https://sky.cs.berkeley.edu/

#### Princeton NLP / Princeton Language and Intelligence / Visual AI

Track:

- NLP, language agents, evaluation, alignment, society.
- Researchers' blogs and GitHub.

Strategic questions:

- Which evaluation and language-agent ideas move into mainstream labs?
- Which papers become practical harness components?

Sources:

- https://pli.princeton.edu/
- https://nlp.princeton.edu/

#### University of Washington NLP / Allen School / Allen Institute for AI

Track:

- UW NLP.
- Allen Institute for AI research, papers, datasets, Semantic Scholar.
- Open models and open datasets.
- Scientific discovery and agent research.

Strategic questions:

- Which open research assets become infrastructure for the broader ecosystem?
- Which datasets and evaluation frameworks should GetInformation adopt?

Sources:

- https://www.cs.washington.edu/research/nlp
- https://allenai.org/
- https://semanticscholar.org/

#### Harvard / Yale / Cornell / Columbia / NYU / UChicago / UIUC / Georgia Tech

Track:

- ML theory.
- Scientific ML.
- Robotics.
- Agents.
- HCI.
- Data systems.
- Security.
- Computational social science.

Strategic questions:

- Which non-frontier-lab academic work explains bottlenecks the companies later productize?
- Which courses, notes, and labs provide learning pathways?

#### Oxford / Cambridge / UCL / Imperial / Edinburgh

Track:

- Oxford OATML, FHI successor ecosystem, ML, robotics, safety.
- Cambridge AI and systems.
- UCL reinforcement learning, DeepMind academic links.
- Imperial robotics and scientific ML.

Strategic questions:

- Which UK/EU academic directions connect to DeepMind and safety policy?
- Which work becomes embedded in government or national AI strategy?

#### ETH Zurich / EPFL / Max Planck / TUM / INRIA

Track:

- Robotics, computer vision, systems, ML theory, scientific ML.
- European AI infrastructure and open models.

Strategic questions:

- Which European research lines are less visible on X but technically important?
- Which methods are suited for reproducible student projects?

#### Tsinghua / Peking / Shanghai AI Lab / HKUST / CUHK / NTU / NUS / KAIST / Seoul National / University of Tokyo

Track:

- Foundation models, multimodal AI, robotics, vision, systems, AI infra.
- Chinese model labs and open-source ecosystems.
- Regional developer communities.
- Bilingual source tracking.

Strategic questions:

- Which research directions emerge first in Chinese or Asian communities?
- Which open models and benchmarks are undertracked by Western sources?
- Which labs create student competitions, scholarships, or research opportunities?

### Independent Research Labs, Startups, and Research-Heavy Companies

Track:

- World Labs / spatial intelligence.
- Sakana AI / evolutionary and collective intelligence approaches.
- Physical Intelligence / robotics foundation models.
- Figure AI / Tesla / robotics / embodied AI.
- Runway / Pika / Luma / Midjourney / generative video and creative AI.
- Cursor / Anysphere, Cognition/Devin, Windsurf, Replit, Kiro, Sourcegraph, OpenHands, Aider, Roo Code.
- Hugging Face, LangChain, LlamaIndex, Modal, Replicate, Together, Fireworks, Baseten.
- Perplexity / search and answer engines.
- Databricks, Snowflake, Scale AI, Palantir, ServiceNow, Salesforce, Adobe, Shopify.

Strategic questions:

- Which small labs reveal the direction before big labs productize it?
- Which tooling companies reveal developer pain sooner than research blogs?
- Which startups show product demand before academic validation?

## Signal Categories to Collect

### 1. Product Surface Signals

Examples:

- Codex goal mode, Automations, locked computer use, browser annotations.
- Claude Code hooks, skills, subagents, MCP, context engineering.
- Gemini CLI, Antigravity, AI Studio, Vertex agent tooling.
- Cursor background agents, codebase indexing, evals.

Interpretation:

- A product feature is usually a crystallized bottleneck.
- If multiple labs ship similar features, it is likely an industry-level constraint.
- If a feature appears in docs before marketing, it may indicate developer pressure.

Questions:

- What bottleneck does this solve?
- What harness primitive does it imply?
- Can GetInformation copy the design as a contract, hook, skill, trace, UI, or evaluator?

### 2. Research Blog Signals

Examples:

- Interpretability papers.
- AI for Science results.
- Safety / red-team research.
- Agent benchmarking.
- Model efficiency.
- Robotics / world model posts.

Interpretation:

- Research blogs reveal lab narrative and priority.
- Repeated blog themes indicate sustained investment.
- A blog post plus hiring plus product feature is much stronger than a blog post alone.

### 3. Paper and Citation Signals

Track:

- New arXiv/OpenReview/Semantic Scholar papers.
- Author affiliations.
- Repeated coauthors.
- Code links.
- Benchmarks.
- Follow-up papers.
- Conference workshops.
- Citations by frontier lab researchers.

Interpretation:

- Papers show method-level movement.
- Author graph shows research teams.
- Code and benchmark adoption show practical traction.

### 4. GitHub and Developer Issue Signals

Track:

- Official repos.
- Release notes.
- High-volume issues.
- Reopened bugs.
- Breaking changes.
- Feature requests.
- Community workarounds.
- PRs from core maintainers.

Interpretation:

- GitHub issues reveal real bottlenecks better than marketing.
- A bug category that repeats across products may become a research/product opportunity.

Examples:

- context window overflow
- tool call failures
- memory persistence bugs
- browser control fragility
- auth/session errors
- hallucinated file edits
- model router failures
- latency / cost problems
- eval instability

### 5. Hiring and Team-Formation Signals

Track:

- Research scientist roles.
- Research engineer roles.
- Infra roles.
- GPU kernel engineer roles.
- Eval engineer roles.
- Agent runtime roles.
- Robotics / world model roles.
- Science / biology / chemistry AI roles.
- Enterprise deployment roles.

Interpretation:

- Hiring reveals what a lab cannot solve with existing staff.
- Senior role clusters reveal strategic programs.
- Location matters: MSRA Beijing/Shanghai/Singapore/Tokyo, DeepMind London/Zurich/Mountain View, OpenAI SF, Anthropic SF/London/NY, etc.

### 6. Financial and Capex Signals

Track:

- Quarterly earnings.
- Datacenter capex.
- Cloud revenue.
- GPU demand.
- Long-term compute contracts.
- AI partnership announcements.
- Margin pressure.
- Depreciation.
- Power constraints.
- Stock movement with AI catalyst.

Interpretation:

- Research directions need money and compute.
- Capex validates or contradicts product strategy.
- If a lab announces more agents but capex/hiring focuses on inference serving, the bottleneck may be deployment rather than model training.

### 7. Community and Social Signals

Track:

- X posts by researchers.
- X posts by high-signal builders.
- Hacker News discussion.
- Reddit technical communities.
- linux.do / V2EX / Zhihu.
- YouTube talks / podcasts.
- Discord community patterns.

Interpretation:

- Community detects pain earlier than official docs.
- X often points to original essays, code, papers, or hidden demos.
- Private feeds should influence personal priors but not public facts.

### 8. Events, Competitions, Grants, Scholarships, and Programs

Track:

- OpenAI / Anthropic / Google / Microsoft / NVIDIA developer events.
- Student competitions.
- AI safety grants.
- Open-source maintainer grants.
- Startup credits.
- Cloud credits.
- Research internships.
- Visiting programs.
- Summer schools.
- Workshop deadlines.
- Kaggle / benchmark competitions.
- Apple / Google / Microsoft student developer challenges.
- GitHub Student Developer Pack opportunities.

Interpretation:

- These are personal opportunity signals.
- They should generate action tasks, not just news.

Questions:

- Can I apply?
- What deadline?
- What materials are needed?
- What project can I build to qualify?
- Which StudyOS path should prepare me?

## Cross-Lab Comparison Axes

Every month, generate a cross-lab matrix:

```text
Lab x Research Vector
Lab x Product Surface
Lab x Developer Pain Point
Lab x Paper Theme
Lab x Hiring Signal
Lab x Capex Signal
Lab x Community Feedback
Lab x Personal Opportunity
```

Example dimensions:

```text
agent runtime
coding agents
computer/browser use
context engineering
memory
evals
AI for Science
world models
robotics
multimodal generation
inference efficiency
edge AI
open models
alignment / interpretability
red teaming
AI infra
developer ecosystem
enterprise workflow
education and learning
```

Compare:

- OpenAI vs Anthropic: runtime productivity vs control/safety/context discipline.
- DeepMind vs OpenAI: science/world-model/robotics orientation vs broad agent/product runtime.
- Microsoft vs OpenAI: enterprise integration and cloud distribution vs model/runtime frontier.
- MSRA vs DeepMind: applied industry AI/HCI/systems/low-bit/spatial intelligence vs frontier model/science programs.
- Meta vs Mistral: open ecosystem strategy and distribution.
- NVIDIA vs cloud providers: hardware/software platform capture.
- MIT/CMU/Stanford/Berkeley: academic method generation and open prototype pipeline.

## Inference Framework

Lab strategy inference should be explicit and graded.

```yaml
inference:
  claim: "Lab X is increasing investment in long-horizon agent runtime."
  claim_type: inference
  confidence: medium
  evidence:
    official_release_notes: [...]
    research_blog: [...]
    papers: [...]
    github_issues: [...]
    hiring: [...]
    finance: [...]
    researcher_posts: [...]
  counter_evidence:
    - "No repeated hiring signal yet."
    - "Feature may be a product experiment, not a research program."
  missing_evidence:
    - "Need role postings."
    - "Need repeated release pattern."
    - "Need developer adoption data."
  watchpoints:
    - "Next SDK release."
    - "Conference papers."
    - "GitHub issue close pattern."
```

Confidence levels:

```text
low: one or two weak signals only
medium: repeated official/product/research signals but missing resource validation
high: official + papers + product + hiring/community/finance alignment
very_high: multi-quarter pattern with repeated releases, teams, papers, and adoption
```

## Report Products

### Daily Brief Section

Add a section:

```markdown
## Corporate Lab Strategy

### OpenAI / Codex / Agents

核心判断：

事件与证据：

它暴露的瓶颈：

研究方向推断：

与 Anthropic / DeepMind / Microsoft 的对照：

对 GetInformation 的启发：

可执行实验：

下一轮监控：
```

### Weekly Lab Strategy Brief

Generate weekly:

```markdown
# AI Lab Strategy Weekly

## One-line Thesis

## Cross-Lab Movement Map

## Strongest Resource Allocation Signals

## Emerging Bottlenecks

## Early Opportunities

## Lab Cards

## University Lab Signals

## Developer Pain Points

## Finance / Capex Validation

## Personal Action Queue

## Source Index
```

### Monthly Research Direction Map

Generate monthly:

```markdown
# AI Research Direction Map

## Top 10 Research Vectors

## Labs Moving Together

## Contradictions and Divergences

## People / Paper / Product Graph

## Opportunities for My Research

## Experiments to Build

## StudyOS Learning Paths
```

## Collector Requirements

### New / Expanded Collectors

```text
official_release_collector
research_blog_collector
developer_docs_collector
github_repo_collector
github_issue_collector
community_forum_collector
hiring_signal_collector
earnings_call_collector
researcher_x_blog_collector
conference_program_collector
course_notes_collector
grant_competition_collector
university_lab_collector
lab_people_collector
```

### Source Documents

Every collector should write:

```text
raw_events
normalized_events
source_documents
document_chunks
media_assets
entity_edges
provenance_json
source_health
```

### Required Metadata

```yaml
lab_id:
organization_type:
source_type:
evidence_tier:
research_vector:
product_surface:
people:
papers:
repos:
issues:
hiring_roles:
finance_links:
community_feedback:
privacy_scope:
confidence:
claim_type:
```

## Scoring Additions

Add features to `signal_scores`:

```text
lab_strategy_relevance
resource_allocation_signal
bottleneck_exposure
cross_lab_convergence
research_to_product_bridge
developer_pain_density
personal_opportunity_score
source_tier_strength
```

Promotion rule:

```text
If a signal has high lab_strategy_relevance + bottleneck_exposure + cross_lab_convergence,
it can be promoted even if it is not a traditional paper/news item.
```

But:

```text
thin homepage snippets cannot promote unless linked to complete source documents.
```

## Opportunity Detection

The system should explicitly produce `opportunity_vectors`.

Types:

```text
research_opportunity
learning_opportunity
student_competition
scholarship_or_credit
open_source_maintainer_benefit
startup_product_gap
tooling_gap
benchmark_gap
experiment_gap
course_to_project_path
```

Example:

```yaml
opportunity:
  title: "Build a local eval harness for long-horizon research agents"
  source_signals:
    - Codex Goal Mode
    - Claude Code hooks
    - Anthropic context engineering
    - GitHub issues about agent drift
  why_now: "Multiple labs are productizing long-task control primitives."
  first_step: "Create a 20-task benchmark using GetInformation exploration tasks."
  1_day_smoke_test: "Run baseline agent with no critic vs critic loop."
  1_week_project: "Implement trace-level evaluator and dashboard."
  1_month_research: "Compare context allocation strategies across tasks."
```

## Lab Strategy Card Schema

```yaml
lab_strategy_card:
  lab_id:
  lab_name:
  organization_type:
  summary:
  current_research_vectors:
    - vector_id:
      evidence_strength:
      supporting_sources:
      counter_evidence:
      open_questions:
  product_surface_signals:
    - product:
      feature:
      implied_bottleneck:
      comparable_features:
  paper_signals:
    - paper_id:
      method:
      connected_people:
      connected_product:
  developer_pain_points:
    - pain_point:
      source:
      issue_count:
      severity:
  resource_signals:
    hiring:
    capex:
    partnerships:
    events:
  forecasts:
    - claim:
      horizon:
      trigger:
      falsifier:
  personal_actions:
    - study:
    - build:
    - track:
    - apply:
```

## Watchlist: Organizations and Sources

### Frontier / Corporate

```text
OpenAI
Anthropic
Google DeepMind
Google Research
Google AI / Gemini / Vertex AI
Meta AI / FAIR
Microsoft Research
Microsoft Research Asia
Microsoft AI
GitHub / Copilot
NVIDIA Research
xAI
Mistral AI
Cohere
AI21
Perplexity
Hugging Face
Databricks
Snowflake
Palantir
Salesforce AI Research
Adobe Research
Apple ML Research
Amazon AGI / AWS AI Labs
IBM Research
Tencent AI Lab
Alibaba Qwen / DAMO
ByteDance Seed
Baidu Research
Huawei Noah's Ark Lab
Shanghai AI Lab
01.AI
DeepSeek
Moonshot AI / Kimi
Zhipu AI
MiniMax
StepFun
```

### University / Academic

```text
MIT CSAIL
MIT EECS
MIT Schwarzman College of Computing
CMU Machine Learning Department
CMU Language Technologies Institute
CMU Robotics Institute
CMU Human-Computer Interaction Institute
Stanford SAIL
Stanford HAI
Stanford CRFM
Stanford NLP
Stanford Vision and Learning
UC Berkeley BAIR
Berkeley Sky Computing
Princeton NLP / PLI
UW NLP / Allen School
Allen Institute for AI
Cornell Tech / Cornell ML
Harvard ML / Kempner Institute
Yale NLP / AI
Columbia NLP / Systems / Robotics
NYU Center for Data Science
UIUC CS / ML / Systems
Georgia Tech ML / Robotics / HCI
UT Austin ML / Robotics
UMich AI Lab
UChicago Data Science / ML
Oxford ML / OATML
Cambridge AI / Systems
UCL Centre for AI
Imperial AI / Robotics
Edinburgh Informatics
ETH AI Center
EPFL AI Center
Max Planck Intelligent Systems
TUM AI / Robotics
INRIA
MILA
Vector Institute
University of Toronto
University of Montreal
KAIST AI
Seoul National AI
University of Tokyo AI
NUS AI
NTU AI
HKUST AI
CUHK MMLab
Tsinghua KEG / THU NLP / AIR
Peking University AI
Shanghai Jiao Tong AI
Zhejiang University AI
```

### Developer Ecosystem / Tooling

```text
Cursor / Anysphere
Windsurf
Kiro
Replit
Cognition / Devin
Sourcegraph
OpenHands
Aider
Roo Code
Continue
LangChain
LlamaIndex
DSPy
Haystack
CrewAI
AutoGen
Semantic Kernel
MCP servers
Browser-use
Playwright MCP
E2B
Modal
Replicate
Together
Fireworks
Baseten
Groq
Lambda Labs
CoreWeave
RunPod
```

### Finance / Infra

```text
NVIDIA
AMD
Intel
TSMC
ASML
Broadcom
Marvell
Micron
SK Hynix
Samsung
Supermicro
Dell
HPE
Arista
Vertiv
CoreWeave
Oracle Cloud
Microsoft Azure
Google Cloud
AWS
Cloudflare
DigitalOcean
```

## Analysis Lanes

Add or strengthen these lanes:

```text
lab_strategy_agent
resource_allocation_agent
developer_pain_agent
paper_to_product_agent
university_lab_signal_agent
finance_capex_agent
community_feedback_agent
opportunity_compiler_agent
cross_lab_comparison_agent
skeptical_strategy_critic
```

### `lab_strategy_agent`

Infers research direction from official, paper, product, people, and hiring evidence.

### `resource_allocation_agent`

Looks for budget, hiring, capex, infra, partnership, and org signals.

### `developer_pain_agent`

Reads GitHub issues, forum posts, community complaints, and bug patterns.

### `paper_to_product_agent`

Connects papers to features, SDKs, runtime primitives, and product surfaces.

### `university_lab_signal_agent`

Tracks university labs, courses, papers, and student opportunities.

### `finance_capex_agent`

Links lab strategy with compute supply, cloud capex, semiconductor constraints, and market reactions.

### `opportunity_compiler_agent`

Turns strategic signals into actionable:

```text
read
track
apply
build
replicate
experiment
learn
write
```

## Quality Gates

Reject a lab strategy claim if:

- It is based only on one marketing page.
- It has no source document chunks.
- It confuses product marketing with research direction.
- It treats X commentary as fact.
- It claims internal resource allocation without hiring/finance/org evidence.
- It fails to name a bottleneck.
- It fails to generate a personal action or experiment.
- It does not distinguish fact, inference, forecast, and private prior.

Accept a strong lab strategy signal when:

- It has repeated evidence over time.
- It links official product updates to papers or engineering posts.
- It is supported by hiring, GitHub issues, or finance/capex.
- Other labs show similar movement.
- It reveals a bottleneck or method pattern.
- It can become a concrete GetInformation / StudyOS experiment.

## Example Analysis: Codex / Claude / Gemini Agent Runtime

Question:

```text
Are frontier labs converging on long-horizon agent runtime?
```

Evidence to collect:

- OpenAI Codex updates: goal mode, Automations, app context, browser annotations, locked computer use.
- Anthropic Claude Code: hooks, skills, MCP, subagents, context engineering, Claude for Chrome.
- Google Gemini / Antigravity / AI Studio / Vertex AI agent tooling.
- Cursor / Windsurf / Kiro / Devin developer workflows.
- GitHub issues about tool calls, context, task drift, browser fragility, memory, evals.
- Papers on ReAct, Reflexion, SWE-agent, agent benchmarks, context engineering, tool use.

Inference:

```text
The bottleneck is no longer only model intelligence.
The bottleneck is controlled execution: context selection, persistence,
tool reliability, traceability, safe autonomy, and human approval.
```

Personal opportunity:

```text
Build a private research OS benchmark for long-horizon research agents:
source discovery -> evidence reading -> deep research -> experiment plan -> report -> next tasks.
```

## Example Analysis: Microsoft / MSRA

Question:

```text
What does Microsoft Research Asia's public surface suggest about regional AI research priorities?
```

Signals:

- AI Foundation & Systems.
- Low-bit quantization and 1-bit LLMs.
- Societal AI and HCI.
- Industry RAG / PIKE-RAG.
- Financial market simulation.
- Spatial intelligence and 3D generation.
- Speech and longform ASR.
- Academic collaborations and StarTrack / StarBridge programs.

Possible inference:

```text
MSRA appears to sit at a junction of foundation systems, efficient model deployment,
HCI/social AI, industrial RAG, and spatial/multimedia AI. This is not only paper research;
it is close to Microsoft enterprise, Azure, Copilot, and Asia-Pacific industry deployment.
```

Personal opportunity:

```text
Track MSRA as a source for efficient model systems, applied RAG, HCI, speech,
and spatial intelligence. Add its programs and events to the scholarship/opportunity lane.
```

## Example Analysis: MIT CSAIL / CMU

Question:

```text
What do MIT CSAIL and CMU reveal that corporate labs may productize later?
```

MIT CSAIL:

- Strong in AI/ML, robotics, systems, theory, language, graphics/vision, computational biology.
- Useful for method foundations, systems prototypes, robotics, and course-backed learning paths.

CMU:

- Strong in ML, language technologies, robotics, HCI, AI for education, autonomous systems.
- Useful for prototype-driven applied AI, robotics, language agents, human-centered systems, and educational AI.

Personal opportunity:

```text
Use university labs as early method sensors and course-note sources.
Convert their papers/courses into StudyOS learning paths and reproducible projects.
```

## Implementation Backlog

P0:

- Add `corporate_lab_strategy` branch/topic.
- Add lab strategy source universe entries for Microsoft, MSRA, MIT CSAIL, CMU, Stanford, Berkeley, DeepMind, OpenAI, Anthropic.
- Add scoring features: `lab_strategy_relevance`, `resource_allocation_signal`, `bottleneck_exposure`.
- Prevent thin homepage snippets from becoming Top daily signals.
- Separate `record_context`, `topic_background`, and `lab_strategy_context`.

P1:

- Implement `github_issue_collector`.
- Implement `hiring_signal_collector`.
- Implement `developer_docs_collector`.
- Implement `weekly_lab_strategy_brief`.
- Add WebUI view for lab strategy cards.

P2:

- Add cross-lab comparison dashboard.
- Add opportunity calendar for grants/competitions/student benefits.
- Add finance/capex validation matrix.
- Add source-to-StudyOS learning path generator.

## Source References

Use these as initial official seed URLs:

- OpenAI Research: https://openai.com/research/
- OpenAI Developers: https://developers.openai.com/
- Anthropic Research: https://www.anthropic.com/research
- Anthropic Engineering: https://www.anthropic.com/engineering
- Google DeepMind Blog: https://deepmind.google/blog/
- Google Research: https://research.google/
- Meta AI Research: https://ai.meta.com/research/
- Microsoft Research AI: https://www.microsoft.com/en-us/research/research-area/artificial-intelligence/
- Microsoft Research Asia: https://www.microsoft.com/en-us/research/lab/microsoft-research-asia/
- MIT CSAIL Research: https://www.csail.mit.edu/research
- MIT CSAIL Machine Learning: https://www.csail.mit.edu/research/machine-learning
- MIT EECS AI/ML: https://www.eecs.mit.edu/research/explore-all-research-areas/artificial-intelligence-and-machine-learning/
- CMU AI: https://ai.cmu.edu/
- CMU AI Research and Policy Impact: https://ai.cmu.edu/research-and-policy-impact
- CMU Machine Learning Department: https://ml.cmu.edu/research/index
- CMU Language Technologies Institute: https://www.lti.cs.cmu.edu/
- CMU Robotics Institute: https://www.ri.cmu.edu/
- Stanford AI Lab: https://ai.stanford.edu/
- Stanford HAI Research: https://hai.stanford.edu/research
- Stanford AI Index: https://hai.stanford.edu/ai-index
- Berkeley BAIR Blog: https://bair.berkeley.edu/blog/
- Allen AI: https://allenai.org/
- Semantic Scholar: https://www.semanticscholar.org/
- NVIDIA Research: https://research.nvidia.com/
- NVIDIA Developer Blog: https://developer.nvidia.com/blog/
