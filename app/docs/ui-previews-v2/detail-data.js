window.GETINFO_DETAIL_ITEMS = {
  glasswing: {
    title: "Project Glasswing",
    score: 92,
    confidence: "high",
    status: "accepted",
    route: "Research Info",
    type: "Research / Security / Workflow",
    sourceLabel: "Anthropic Research",
    sourceUrl: "https://www.anthropic.com/research/glasswing-initial-update?xs=1",
    summary:
      "Anthropic 把漏洞发现流程描述成一个大规模候选发现、人工复核、下游修复协作的 workflow，这和 GetInformation 里的 candidate queue、curator review、quality gate 很接近。",
    sourcePreview:
      "原文预览应首先展示来源正文或首段内容。在正式系统里，这里应读取 canonical page、截图或结构化抽取结果；在这个预览里先用内容预览占位，表示“打开条目后先看正文，再回到底部看链接和结构化信息”。",
    links: [
      { label: "Canonical source", url: "https://www.anthropic.com/research/glasswing-initial-update?xs=1" },
      { label: "Daily brief item", url: "file:///Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/reports/2026-05-23/ai-daily-brief.zh.md" },
    ],
    taxonomy: [
      ["Category", "security research"],
      ["Priority route", "research_info"],
      ["Evidence mode", "official source + downstream validation"],
      ["Collection lane", "public collector"],
    ],
    wikiLinks: [
      { label: "Anthropic wiki", href: "?page=sources#anthropic" },
      { label: "Security workflow topic", href: "?page=sources#security-workflow" },
      { label: "Candidate queue policy", href: "?page=settings#candidate-policy" },
    ],
    relations: [
      ["People", "Anthropic research team"],
      ["Graph edges", "workflow reference · vulnerability triage · evaluator loop"],
      ["Suggested follow-up", "deep dive into review loop and measurement design"],
    ],
    strength: {
      trust: 94,
      novelty: 82,
      graph: 71,
      actionability: 89,
    },
  },
  codex_updates: {
    title: "Codex updates: richer context, goal mode, browser improvements, and locked use",
    score: 90,
    confidence: "high",
    status: "accepted",
    route: "AI Info",
    type: "Runtime / Coding Agent / Workflow",
    sourceLabel: "OpenAI release notes",
    sourceUrl: "https://help.openai.com/en/articles/6825453-chatgpt-release-notes",
    summary:
      "这一组更新说明 Codex 更像长期执行层而不是一次性助手。对这个项目来说，最重要的是 richer context、Goal mode、browser annotations 和 remote locked use 这类能力的系统含义。",
    sourcePreview:
      "正式系统里，这里应先展示 release note 的正文块或抓取到的片段，再给用户跳到原文。这个预览把“原文视图”放在摘要之后，表示细读时先吸收内容，再回到底部核对链接与结构化标签。",
    links: [
      { label: "Canonical source", url: "https://help.openai.com/en/articles/6825453-chatgpt-release-notes" },
      { label: "GetInformation design note", url: "file:///Users/mengqingliu/Project/GetInformation/getinformation-codex/docs/architecture/webui-review-synthesis.md" },
    ],
    taxonomy: [
      ["Category", "runtime workflow"],
      ["Priority route", "ai_info"],
      ["Evidence mode", "official release note"],
      ["Collection lane", "public collector"],
    ],
    wikiLinks: [
      { label: "Codex runtime wiki", href: "?page=sources#codex-runtime" },
      { label: "Automation & repair patterns", href: "?page=settings#repair-jobs" },
      { label: "HTML artifact reader", href: "?page=dashboard#brief" },
    ],
    relations: [
      ["People", "OpenAI product / runtime teams"],
      ["Graph edges", "goal mode · browser use · remote operation"],
      ["Suggested follow-up", "extract runtime primitives into GetInformation supervisor lane"],
    ],
    strength: {
      trust: 92,
      novelty: 79,
      graph: 84,
      actionability: 93,
    },
  },
  coscientist: {
    title: "Google I/O + Co-Scientist line",
    score: 82,
    confidence: "medium-high",
    status: "accepted",
    route: "AI Info",
    type: "Research Assistant / Search / Lab Workflow",
    sourceLabel: "Google / DeepMind",
    sourceUrl: "https://deepmind.google/blog/co-scientist-a-multi-agent-ai-partner-to-accelerate-research/",
    summary:
      "Google 与 DeepMind 这条线的重要性不在于一条单独新闻，而在于它把 AI search、multi-agent reasoning、research assistance 和 lab workflow 连成了一条演进路径。",
    sourcePreview:
      "在真实产品中，这里可以先展示博客正文段落、演示图、相关 X discussion 摘要，再用结构化分类说明它为什么是 watchlist 还是 accepted signal。",
    links: [
      { label: "Canonical source", url: "https://deepmind.google/blog/co-scientist-a-multi-agent-ai-partner-to-accelerate-research/" },
      { label: "Google I/O announcements", url: "https://blog.google/innovation-and-ai/technology/ai/google-io-2026-all-our-announcements/" },
    ],
    taxonomy: [
      ["Category", "lab workflow"],
      ["Priority route", "ai_info / research_info bridge"],
      ["Evidence mode", "official source + media synthesis"],
      ["Collection lane", "public collector"],
    ],
    wikiLinks: [
      { label: "DeepMind wiki", href: "?page=sources#deepmind" },
      { label: "Research assistant topic", href: "?page=sources#research-assistant" },
      { label: "Labs survey", href: "?page=settings#lab-survey" },
    ],
    relations: [
      ["People", "DeepMind researchers · Google AI"],
      ["Graph edges", "search agents · scientist assistants · lab tooling"],
      ["Suggested follow-up", "track labs and papers rather than only product messaging"],
    ],
    strength: {
      trust: 88,
      novelty: 74,
      graph: 86,
      actionability: 72,
    },
  },
  virgin_case: {
    title: "Virgin Atlantic case study",
    score: 76,
    confidence: "high",
    status: "shortlisted",
    route: "Watch",
    type: "Enterprise Case Study",
    sourceLabel: "OpenAI case study",
    sourceUrl: "https://openai.com/index/virgin-atlantic",
    summary:
      "这类案例研究的技术密度不一定最高，但非常适合观察 agent 在真实团队里的摆放位置、监督方式和 adoption pattern，所以它更像深读素材而不是首页头条。",
    sourcePreview:
      "真实系统中，这里会展示案例正文的关键段落、采用背景、落地 workflow，以及相关 repo、团队或 secondary sources 的补充证据。",
    links: [
      { label: "Canonical source", url: "https://openai.com/index/virgin-atlantic" },
      { label: "AI daily brief", url: "file:///Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/reports/2026-05-23/ai-daily-brief.zh.md" },
    ],
    taxonomy: [
      ["Category", "enterprise workflow"],
      ["Priority route", "watchlist / applied_ai"],
      ["Evidence mode", "official case study"],
      ["Collection lane", "public collector"],
    ],
    wikiLinks: [
      { label: "Enterprise agent cases", href: "?page=sources#enterprise-cases" },
      { label: "Adoption patterns", href: "?page=settings#adoption-patterns" },
      { label: "OpenAI org", href: "?page=sources#openai" },
    ],
    relations: [
      ["People", "OpenAI product teams · Virgin Atlantic engineering stakeholders"],
      ["Graph edges", "case study · enterprise deployment · workflow adoption"],
      ["Suggested follow-up", "extract reusable supervision and rollout patterns"],
    ],
    strength: {
      trust: 85,
      novelty: 63,
      graph: 68,
      actionability: 77,
    },
  },
};
