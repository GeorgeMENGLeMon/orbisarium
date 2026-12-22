import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { EntityGraphPayload, LibraryProfile, StreamData } from "./client";
import type { ObservatoryDraft, ObservatoryIssueBrief } from "./observatoryClient";
import EntityGraphCanvas from "./EntityGraphCanvas";
import ObservatoryBriefView from "./ObservatoryBriefView";
import ObservatoryDraftPanel from "./ObservatoryDraftPanel";
import StreamLibrary from "./StreamLibrary";
import StreamLibraryProfile from "./StreamLibraryProfile";

const clientMocks = vi.hoisted(() => ({
  getLibrary: vi.fn(),
  addLibraryProfile: vi.fn(),
  addLibraryChannel: vi.fn(),
  removeLibraryChannel: vi.fn(),
  refreshLibraryProfile: vi.fn(),
  resetLibraryReplay: vi.fn(),
  getEntityGraph: vi.fn(),
}));
const observatoryMocks = vi.hoisted(() => ({
  getGeoBoard: vi.fn().mockResolvedValue({counts:{},scans:[],drafts:[],judgments:[],total:0,items:[]}),
  getObservatoryIssues: vi.fn(),
  searchObservatory: vi.fn(),
  createObservatoryDraft: vi.fn(),
  commitObservatoryDraft: vi.fn(),
  updateLibraryReadingProgress: vi.fn(),
}));

vi.mock("./client", () => clientMocks);
vi.mock("./observatoryClient", () => observatoryMocks);

const emptyStream: StreamData = {
  items: [],
  state: { hand: "right", revealedIds: [], readIds: [], savedIds: [], notes: [], bookmarks: [] },
  graph: { nodes: [], edges: [] },
};

const shunyuAlfredProfile: LibraryProfile = {
  id: "person_shunyu_yao_alfred",
  name: "Shunyu Yao (姚顺宇 / Alfred)",
  kind: "person",
  origin: "observatory",
  checkedOn: "2026-12-02",
  why: "物理/量子多体背景，转向大模型与 RL 算法研究；与同名学者姚顺雨严格分离。",
  status: "deep_curated",
  autoCapture: "unverified",
  topics: ["reinforcement-learning", "physics", "llm"],
  channels: [
    {
      id: "ch_homepage",
      kind: "website",
      url: "https://alfredyao.github.io/",
      evidenceUrl: "https://alfredyao.github.io/",
      sourceRole: "homepage_identity",
      sourceRoleLabel: "个人主页 / 身份页",
      captureStatus: "manual_only",
      verificationStatus: "verified_identity",
      note: "主页 CV 明确区分于 Princeton/OpenAI 的姚顺雨。",
    },
    {
      id: "ch_scholar",
      kind: "scholar",
      url: "https://scholar.google.com/citations?user=example-alfred",
      evidenceUrl: "https://alfredyao.github.io/",
      sourceRole: "academic_index",
      sourceRoleLabel: "学术索引 (Scholar)",
      captureStatus: "rate_limited",
      verificationStatus: "verified_identity",
      note: "Google Scholar 限流，不填假引用量。",
    },
  ],
  activity: [],
  dossier: {
    sourceAtlasFile: "app/docs/research/source-atlas/shunyu-yao-two-researchers.md",
    checkedOn: "2026-12-02",
    aliases: ["Shunyu Yao", "姚顺宇", "alfredyao"],
    scholarId: "alfredyao-demo-id",
    identityBoundary: "清华大学姚班 / Stanford 物理博士背景（alfredyao），与 ysymyth 并非同一人。",
    disambiguation: "切勿将 ReAct / Tree of Thoughts（姚顺雨 ysymyth）误归至姚顺宇档案。",
    distinguishedFrom: [
      {
        profileId: "person_shunyu_yao",
        name: "Shunyu Yao (姚顺雨 / ysymyth)",
        reason: "同名学者，研究 ReAct / SWE-bench / The Second Half。",
      },
    ],
    affiliations: [
      {
        institution: "Anthropic (reported 2025)",
        role: "Researcher (former Stanford Physics PhD)",
        status: "current_reported",
        sourceUrl: "https://alfredyao.github.io/",
        asOfDate: "2025-10",
        checkedOn: "2026-12-02",
        note: "按主页公开记录核对，标注核查日期。",
      },
    ],
    researchThreads: [
      {
        title: "从物理/量子多体到 RL 算法",
        period: "2019–2026",
        summary: "关注模型缩放与强化学习泛化机制。",
        links: [{ label: "个人主页", url: "https://alfredyao.github.io/" }],
      },
    ],
    readingOrder: [
      {
        id: "alfred-step-1",
        order: 1,
        title: "主页与 CV 身份边界核对",
        url: "https://alfredyao.github.io/",
        why: "先建立与 ysymyth 的严格区分。",
        scopeNote: "核对截至 2026-12-02。",
        completed: false,
      },
      {
        id: "alfred-step-2",
        order: 2,
        title: "Physics of Language Models / RL 公开笔记",
        url: "https://alfredyao.github.io/notes",
        why: "理解其从物理直觉切入大模型研究的方法论。",
        completed: false,
      },
    ],
    openQuestions: ["2026 年公开技术报告是否继续聚焦 RL 算法可解释性？"],
    watchSignals: ["主页 CV 或 arXiv 署名更新。"],
    citationSnapshot: {
      capturedOn: "2026-08-04",
      sourceUrl: "https://scholar.google.com/citations?user=example-alfred",
      status: "snapshot_only",
      note: "历史人工截屏，仅代表 2026-08-04 当时数值，不代表当前实时引用。",
      entries: [{ title: "Representative Paper", citations: 1234, note: "历史截面样本" }],
    },
    relations: [
      {
        id: "rel_homonym_shunyu",
        otherProfileId: "person_shunyu_yao",
        otherName: "Shunyu Yao (姚顺雨 / ysymyth)",
        direction: "bidirectional",
        relationType: "homonym_distinction",
        epistemic: "supported",
        label: "同名消歧（两位独立学者）",
        note: "独立主页与论文列表，互不混并。",
        sourceUrl: "https://alfredyao.github.io/",
        checkedOn: "2026-12-02",
        isCollaboration: false,
      },
    ],
  },
};

const issue01Fixture: ObservatoryIssueBrief = {
  id: "issue-01-2026-11-23",
  issueNumber: 1,
  title: "Orbisarium 观察简报 · 第 1 期",
  subtitle: "2026-11-23 至 2026-11-30 固定验收样本",
  windowStart: "2026-11-23",
  windowEnd: "2026-11-30",
  windowTimezone: "Asia/Shanghai",
  verifiedDate: "2026-12-02",
  provenance: {
    sourcePath: "app/docs/research/observatory/issue-01-2026-11-23.md",
    sourceSha256: "abc123",
    referenceSample: true,
    note: "固定结构化参考样本。",
  },
  thesis: "本期重点区分发布方自述、独立使用者记录与已有研究反例，避免将多渠道转载误算为多条独立证据。",
  events: [
    {
      id: "E1",
      title: "Decider v2（Agent 工作流控制面发布）",
      category: "Agent / Tooling",
      eventDate: "2026-11-25",
      publishedDate: "2026-11-25",
      verifiedDate: "2026-12-02",
      dateDivergenceNote: "v2 为新版发布，不自动继承 v1 的降本数据。",
      versionScope: "仅计入 Decider v2 公开说明，不继承 v1 降本指标。",
      inheritsPriorVersionMetrics: false,
      summary: "厂商公布 v2 调度能力，但缺少独立团队复现。",
      primaryUrl: "https://example.org/decider-v2",
      mergedSourceUrls: ["https://example.org/decider-v2"],
      mergedSourceNotes: ["已合并 3 处二手转载，仅记 1 条发布方证据。"],
      independentEvidenceCount: 1,
      claims: [
        {
          id: "c1",
          text: "厂商宣称多步调用更稳。",
          evidenceTag: "vendor_claim",
          sourceUrl: "https://example.org/decider-v2",
          scopeNote: "发布方一手声明，尚未独立复测。",
        },
      ],
    },
    {
      id: "E6",
      title: "DragonCam 空间站外置相机回传影像",
      category: "Space / Hardware",
      eventDate: "2026-11-09",
      photoCapturedDate: "2026-11-09",
      publishedDate: "2026-11-24",
      verifiedDate: "2026-12-02",
      dateDivergenceNote: "相机早期已安装，照片拍摄于 2026-11-09，官方公告发布于 2026-11-24，三者日期需拆分。",
      versionScope: "严格区分安装日、拍摄日与首发公告日。",
      inheritsPriorVersionMetrics: false,
      summary: "官方于 11-24 发布 11-09 拍摄的高清影像。",
      primaryUrl: "https://example.org/dragoncam",
      mergedSourceUrls: ["https://example.org/dragoncam"],
      independentEvidenceCount: 1,
      claims: [],
    },
  ],
  deduplicationRules: ["同一发布稿的多平台转载只计 1 条发布方证据。"],
  deepInvestigation: {
    id: "inv-agent-review",
    title: "Agent 代码评审在真实仓库中是否能直接替代人工把关？",
    question: "对比发布方演示、独立使用者反馈与已有软件工程评测反例。",
    linkedEventId: "E1",
    verdict: "现阶段仍只能作为受控辅助检查，不能替代人工审阅。",
    verdictBoundary: "结论基于截至 2026-12-02 的公开资料，后续若有独立对照复现需修订。",
    whatWouldChangeVerdict: "5 个公开 PR 的双盲对照复现记录。",
    evidenceItems: [
      {
        id: "ev-vendor",
        roleLabel: "发布方演示",
        evidenceTag: "vendor_claim",
        sourceTitle: "Vendor Launch Post",
        sourceUrl: "https://example.org/vendor",
        secondaryUrl: null,
        summary: "演示高召回率，但未公开误报分布。",
        limitation: "属于发布方精选案例。",
      },
      {
        id: "ev-user",
        roleLabel: "独立使用者实测",
        evidenceTag: "independent_user",
        sourceTitle: "Independent Engineer Notes",
        sourceUrl: "https://example.org/user-notes",
        secondaryUrl: null,
        summary: "指出跨文件上下文遗漏与噪音告警。",
        limitation: "样本规模有限。",
      },
      {
        id: "ev-counter",
        roleLabel: "已有研究反例",
        evidenceTag: "prior_counterexample",
        sourceTitle: "Prior Benchmark Study",
        sourceUrl: "https://example.org/prior-study",
        secondaryUrl: null,
        summary: "历史评测表明复杂架构回归仍高漏报。",
        limitation: "针对上一代模型，需在新版本上复核。",
      },
      {
        id: "ev-unverified",
        roleLabel: "社区传闻指标",
        evidenceTag: "unverified",
        sourceTitle: "Unverified Thread",
        sourceUrl: "https://example.org/thread",
        secondaryUrl: null,
        summary: "未附可复现实验脚本。",
        limitation: "待独立核验，不作为判断依据。",
      },
    ],
    proposedExperiment: {
      title: "5 个公开 PR 观察模式对照",
      status: "not_executed",
      statusLabel: "未执行",
      executed: false,
      note: "仅作为后续可执行验证设计，当前明确处于未执行状态，严禁标注已跑通过。",
      prCategories: ["权限边界修复", "状态机并发改动", "数据迁移脚本"],
    },
  },
  coverageGaps: [
    {
      id: "gap-1",
      title: "缺乏独立团队针对 Decider v2 的成本复测",
      detail: "公开渠道暂无第三方 token/时延基准。",
      url: "https://example.org/decider-v2",
    },
  ],
};

beforeEach(() => {
  vi.resetAllMocks();
  clientMocks.getLibrary.mockResolvedValue({ profiles: [shunyuAlfredProfile], candidates: [] });
  observatoryMocks.getObservatoryIssues.mockResolvedValue({ issues: [issue01Fixture] });
});

it("renders Living Library dossier with homonym boundary, three-axis channels, and checkable reading progress", async () => {
  const user = userEvent.setup();
  const onRefresh = vi.fn();
  const onSelectProfile = vi.fn();
  const onOpenInGraph = vi.fn();

  const updatedProfile: LibraryProfile = {
    ...shunyuAlfredProfile,
    dossier: {
      ...shunyuAlfredProfile.dossier!,
      readingOrder: shunyuAlfredProfile.dossier!.readingOrder.map((step, i) =>
        i === 0 ? { ...step, completed: true } : step,
      ),
    },
  };
  observatoryMocks.updateLibraryReadingProgress.mockResolvedValue({
    profileId: shunyuAlfredProfile.id,
    stepId: "alfred-step-1",
    completed: true,
    profile: updatedProfile,
  });

  const { rerender } = render(
    <StreamLibraryProfile
      profile={shunyuAlfredProfile}
      editing={false}
      replay={false}
      onSelectProfile={onSelectProfile}
      onOpenInGraph={onOpenInGraph}
      onEdit={vi.fn()}
      onRefresh={onRefresh}
    />,
  );

  // Homonym disambiguation and cross-link
  const disamb = screen.getByTestId("dossier-disambiguation");
  expect(disamb).toHaveTextContent("身份消歧边界");
  expect(disamb).toHaveTextContent("ReAct / Tree of Thoughts");
  await user.click(within(disamb).getByRole("button", { name: /查看 Shunyu Yao \(姚顺雨/ }));
  expect(onSelectProfile).toHaveBeenCalledWith("person_shunyu_yao");

  // Dated affiliation with source link
  expect(screen.getByText("Anthropic (reported 2025)")).toBeVisible();
  expect(screen.getByText("当前报道")).toBeVisible();
  expect(screen.getByRole("link", { name: "来源依据：Anthropic (reported 2025)" })).toHaveAttribute(
    "href",
    "https://alfredyao.github.io/",
  );

  // Historical citation snapshot labeled explicitly as snapshot_only
  expect(screen.getByText("仅历史截面 · 2026-08-04")).toBeVisible();

  // Three-axis channel chips inside Channels
  const scholarAxes = screen.getByTestId("channel-axes-ch_scholar");
  expect(scholarAxes).toHaveTextContent("学术索引 (Scholar)");
  expect(scholarAxes).toHaveTextContent("限流 / 拒绝抓取");
  expect(scholarAxes).toHaveTextContent("身份已核对");

  // Explainable cross-object relation & graph jump
  const relSection = screen.getByRole("list", { name: "可解释跨对象关系" });
  expect(relSection).toHaveTextContent("同名消歧（非同一人）");
  expect(relSection).toHaveTextContent("已核验依据");
  await user.click(within(relSection).getByRole("button", { name: /关系图谱/ }));
  expect(onOpenInGraph).toHaveBeenCalledWith(shunyuAlfredProfile.id);

  // Checkable recommended reading order persisted to overlay
  expect(screen.getByTestId("reading-order-count")).toHaveTextContent("0/2 已读");
  await user.click(screen.getByRole("checkbox", { name: "标记已读：主页与 CV 身份边界核对" }));
  expect(observatoryMocks.updateLibraryReadingProgress).toHaveBeenCalledWith(
    "person_shunyu_yao_alfred",
    "alfred-step-1",
    true,
  );
  expect(onRefresh).toHaveBeenCalledWith(updatedProfile);

  rerender(
    <StreamLibraryProfile
      profile={updatedProfile}
      editing={false}
      replay={false}
      onSelectProfile={onSelectProfile}
      onOpenInGraph={onOpenInGraph}
      onEdit={vi.fn()}
      onRefresh={onRefresh}
    />,
  );
  expect(screen.getByTestId("reading-order-count")).toHaveTextContent("1/2 已读");
});

it("requires explicit human review and keeps candidate channels unchecked before committing an Observatory draft", async () => {
  const user = userEvent.setup();
  const onCommitted = vi.fn();
  const onOpenExisting = vi.fn();

  const draftResponse: ObservatoryDraft = {
    draftId: "draft-shunyu-001",
    status: "pending_review",
    modelUsed: false,
    creationMode: "offline_deterministic_template",
    input: "Shunyu Yao",
    suggestedName: "Shunyu Yao",
    suggestedKind: "person",
    disambiguationHint: "检测到库中存在两位同名学者，请先确认主页或论文方向。",
    whyDraft: "待补充跟踪理由",
    researchThreadDraft: "待审阅研究主线",
    identityChecks: [
      {
        severity: "warning",
        code: "homonym_detected",
        message: "发现 2 条同名档案（姚顺宇 alfredyao / 姚顺雨 ysymyth），请勿混并。",
      },
    ],
    homonymWarning: true,
    existingMatches: [
      {
        profileId: "person_shunyu_yao_alfred",
        name: "Shunyu Yao (姚顺宇 / Alfred)",
        kind: "person",
        disambiguation: "alfredyao",
        checkedOn: "2026-12-02",
      },
    ],
    candidateChannels: [
      {
        id: "cand_ch_1",
        kind: "website",
        url: "https://example.org/new-researcher",
        sourceRole: "homepage_identity",
        sourceRoleLabel: "个人主页 / 身份页",
        captureStatus: "unverified",
        verificationStatus: "unverified",
        note: "未自动订阅，需人工核验后勾选。",
        selected: false,
      },
    ],
    readingOrderDraft: [
      { id: "step_1", order: 1, title: "主页核验", url: "https://example.org/new-researcher", why: "确认身份" },
    ],
    openQuestionsDraft: ["该学者当前是否维护独立技术博客？"],
  };

  observatoryMocks.createObservatoryDraft.mockResolvedValue(draftResponse);
  const committedProfile: LibraryProfile = {
    id: "obs_custom_1",
    name: "Shunyu Yao",
    kind: "person",
    origin: "observatory",
    checkedOn: "2026-12-15",
    channels: [],
    activity: [],
  };
  observatoryMocks.commitObservatoryDraft.mockResolvedValue(committedProfile);

  render(
    <ObservatoryDraftPanel
      onCommitted={onCommitted}
      onOpenExisting={onOpenExisting}
      onCancel={vi.fn()}
    />,
  );

  await user.type(screen.getByLabelText("人名、机构名或公开 URL"), "Shunyu Yao");
  await user.click(screen.getByRole("button", { name: "生成待审建档草案" }));

  const reviewForm = await screen.findByTestId("observatory-draft-review");
  expect(reviewForm).toHaveTextContent("状态：待人工审阅 (pending_review)");
  expect(reviewForm).toHaveTextContent("modelUsed=false");
  expect(reviewForm).toHaveTextContent("发现 2 条同名档案");

  // Direct jump to existing homonym profile works
  await user.click(within(reviewForm).getByRole("button", { name: /Shunyu Yao \(姚顺宇/ }));
  expect(onOpenExisting).toHaveBeenCalledWith("person_shunyu_yao_alfred");

  // Candidate channel starts unchecked; commit button is disabled until human review box is checked
  const channelCheckbox = within(reviewForm).getByRole("checkbox", { name: "纳入档案" });
  expect(channelCheckbox).not.toBeChecked();
  const commitBtn = screen.getByTestId("observatory-draft-commit");
  expect(commitBtn).toBeDisabled();

  // Check human review confirmation (leaving candidate channel unchecked) and commit
  await user.click(
    within(reviewForm).getByRole("checkbox", {
      name: /我已人工审阅身份消歧边界与已勾选渠道/,
    }),
  );
  expect(commitBtn).toBeEnabled();
  await user.click(commitBtn);

  expect(observatoryMocks.commitObservatoryDraft).toHaveBeenCalledWith(
    expect.objectContaining({
      draftId: "draft-shunyu-001",
      name: "Shunyu Yao",
      humanReviewed: true,
      channels: [
        expect.objectContaining({
          url: "https://example.org/new-researcher",
          selected: false,
          captureStatus: "unverified",
        }),
      ],
    }),
  );
  expect(onCommitted).toHaveBeenCalledWith(committedProfile);
});

it("renders Issue 1 Observatory brief with deduplicated events, 3-date splits, 4 evidence tags, and not_executed PR replay", async () => {
  render(<ObservatoryBriefView />);

  const brief = await screen.findByTestId("observatory-brief-view");
  expect(brief).toHaveTextContent("Orbisarium 观察简报 · 第 1 期");
  expect(brief).toHaveTextContent("2026-11-23 — 2026-11-30");

  // E1: Decider v2 does not inherit v1 metrics
  const e1 = screen.getByTestId("obs-event-E1");
  expect(e1).toHaveTextContent("不继承 v1 降本数据");
  expect(e1).toHaveTextContent("独立证据 = 1");

  // E6: DragonCam 3-date split (photo date vs published date vs verified date)
  const e6 = screen.getByTestId("obs-event-E6");
  expect(e6).toHaveTextContent("拍摄日：2026-11-09");
  expect(e6).toHaveTextContent("首发公告日：2026-11-24");
  expect(e6).toHaveTextContent("复核日：2026-12-02");

  // Four distinct claim/evidence tags in deep investigation
  const evidenceGrid = screen.getByLabelText("多方证据与反例对照");
  expect(evidenceGrid).toHaveTextContent("发布方自述");
  expect(evidenceGrid).toHaveTextContent("独立使用者记录");
  expect(evidenceGrid).toHaveTextContent("已有研究反例");
  expect(evidenceGrid).toHaveTextContent("待独立核验");

  // Proposed 5-PR experiment strictly labeled not_executed
  const expBox = screen.getByTestId("obs-proposed-experiment");
  expect(expBox).toHaveAttribute("data-status", "not_executed");
  expect(expBox).toHaveTextContent("未执行 (not_executed)");

  // Coverage gaps rendered
  const gaps = screen.getByRole("list", { name: "覆盖盲区与未决项" });
  expect(gaps).toHaveTextContent("缺乏独立团队针对 Decider v2 的成本复测");
});

it("switches between Library profiles and Observatory brief view via Library header tab", async () => {
  const user = userEvent.setup();
  render(<StreamLibrary data={emptyStream} onOpen={vi.fn()} onClose={vi.fn()} />);

  await screen.findByRole("button", { name: /观察简报/ });
  await user.click(screen.getByRole("button", { name: /观察简报/ }));
  expect(await screen.findByText("科技趋势与研究机会")).toBeVisible();
  await user.click(screen.getByText("查看历史观察简报"));
  expect(await screen.findByTestId("observatory-brief-view")).toBeVisible();
});

it("filters Library profiles by dossier alias and opens Observatory drafting from Add profile", async () => {
  const user = userEvent.setup();
  const committedProfile: LibraryProfile = {
    id: "obs_custom_2",
    name: "Song Han",
    kind: "person",
    origin: "observatory",
    checkedOn: "2026-12-15",
    channels: [],
    activity: [],
    dossier: {
      aliases: ["韩松"],
      checkedOn: "2026-12-15",
      disambiguation: "MIT EECS / HAN Lab",
      distinguishedFrom: [],
      affiliations: [],
      researchThreads: [],
      readingOrder: [],
      openQuestions: [],
      watchSignals: [],
      relations: [],
    },
  };
  observatoryMocks.createObservatoryDraft.mockResolvedValue({
    draftId: "draft-songhan",
    status: "pending_review",
    modelUsed: false,
    creationMode: "offline_deterministic_template",
    input: "https://hanlab.mit.edu/songhan",
    suggestedName: "Song Han",
    suggestedKind: "person",
    disambiguationHint: "MIT EECS / HAN Lab",
    whyDraft: "高效 AI 系统与模型压缩",
    researchThreadDraft: "AWQ / SmoothQuant / TinyML",
    identityChecks: [],
    homonymWarning: false,
    existingMatches: [],
    candidateChannels: [],
    readingOrderDraft: [],
    openQuestionsDraft: [],
  });
  observatoryMocks.commitObservatoryDraft.mockResolvedValue(committedProfile);

  render(<StreamLibrary data={emptyStream} onOpen={vi.fn()} onClose={vi.fn()} />);
  const nav = () => within(screen.getByRole("navigation", { name: "Library entities" }));
  await nav().findByRole("button", { name: /Shunyu Yao/ });

  // Search by dossier alias ("alfredyao") keeps Shunyu Yao (Alfred) visible
  const filter = screen.getByRole("searchbox", { name: "Search entities" });
  await user.type(filter, "alfredyao");
  expect(nav().getByRole("button", { name: /Shunyu Yao \(姚顺宇/ })).toBeVisible();

  // Open Add profile -> + Observatory 建档 -> generate -> review -> commit
  await user.click(screen.getByRole("button", { name: "Add" }));
  await user.click(await screen.findByTestId("open-observatory-draft"));
  expect(await screen.findByTestId("observatory-draft-panel")).toBeVisible();

  await user.type(screen.getByLabelText("人名、机构名或公开 URL"), "https://hanlab.mit.edu/songhan");
  await user.click(screen.getByRole("button", { name: "生成待审建档草案" }));
  await screen.findByTestId("observatory-draft-review");
  await user.click(screen.getByRole("checkbox", { name: /我已人工审阅身份消歧边界与已勾选渠道/ }));
  await user.click(screen.getByTestId("observatory-draft-commit"));

  expect(await screen.findByRole("heading", { name: "Song Han" })).toBeVisible();
  expect(screen.getByText("MIT EECS / HAN Lab")).toBeVisible();
});

it("displays explainable thematic_contrast (inference) and talk_host (supported) relations and filters inference edges in EntityGraphCanvas", async () => {
  const graphFixture: EntityGraphPayload = {
    contractVersion: "observatory-v1",
    defaultCenterId: "person_yang_gao",
    perspectives: [{ id: "all", label: "All" }],
    nodes: [
      {
        id: "person_yang_gao",
        label: "Yang Gao (高阳)",
        kind: "person",
        channels: [
          {
            id: "yg_web",
            kind: "website",
            url: "https://yang-gao.weebly.com/",
            sourceRoleLabel: "个人主页 / 身份页",
            captureStatus: "manual_only",
            verificationStatus: "verified_identity",
          },
        ],
      },
      { id: "person_yann_lecun", label: "Yann LeCun", kind: "person" },
      { id: "person_dayi_fan", label: "Dayi Fan", kind: "person" },
      { id: "person_julian_shun", label: "Julian Shun", kind: "person" },
    ],
    edges: [
      {
        id: "edge_contrast",
        source: "person_yang_gao",
        target: "person_yann_lecun",
        kind: "thematic_contrast",
        relationType: "thematic_contrast",
        label: "主题对照：General Flow / ATM ↔ JEPA",
        epistemic: "inference",
        perspectives: ["knowledge"],
        note: "世界模型与物理交互预测路线的主题对照，并非合作或共著关系。",
        sourceUrl: "https://yang-gao.weebly.com/",
        checkedOn: "2026-12-02",
        isCollaboration: false,
        citation: null,
      },
      {
        id: "edge_talk_host",
        source: "person_yang_gao",
        target: "person_dayi_fan",
        kind: "talk_host",
        relationType: "talk_host",
        label: "讲座主持关系",
        epistemic: "supported",
        perspectives: ["evidence"],
        note: "仅讲座主持记录，严禁标成共同作者。",
        sourceUrl: "https://example.org/seminar",
        checkedOn: "2026-12-02",
        isCollaboration: false,
        citation: null,
      },
    ],
    kernelScores: {
      referenceDay: "2026-12-02",
      thresholds: { hot: 1, cold: 0 },
      counts: { hot: 0, warm: 0, cold: 0 },
      items: [],
    },
  };
  clientMocks.getEntityGraph.mockResolvedValue(graphFixture);

  const { container } = render(
    <EntityGraphCanvas
      profileIds={new Set(["person_yang_gao"])}
      items={[]}
      onOpenProfile={vi.fn()}
      onOpenArticle={vi.fn()}
    />,
  );

  const graph = within(await screen.findByRole("group", { name: "Entity graph" }));
  const details = within(screen.getByRole("complementary", { name: "Graph details" }));

  // Node inspector displays three-axis channel statuses
  expect(details.getByText("个人主页 / 身份页")).toBeVisible();
  expect(details.getByText("仅人工核阅 · 身份已核对")).toBeVisible();

  // Inference edge carries data-kind="inference" and explains non-collaboration in inspector
  const contrastEdgeEl = container.querySelector('[data-edge-id="edge_contrast"]');
  expect(contrastEdgeEl).toHaveAttribute("data-kind", "inference");
  fireEvent.click(graph.getByRole("button", { name: /^主题对照：General Flow/ }));
  expect(details.getByText("thematic_contrast")).toBeVisible();
  expect(details.getByText("推断 / 主题对照（非已证合作）")).toBeVisible();
  expect(details.getByText("2026-12-02")).toBeVisible();
  expect(details.getByRole("link", { name: "yang-gao.weebly.com" })).toHaveAttribute(
    "href",
    "https://yang-gao.weebly.com/",
  );

  // Unchecking exploratory links hides inference edges while retaining supported talk_host edges
  fireEvent.click(screen.getByRole("checkbox", { name: "Include exploratory links" }));
  expect(container.querySelector('[data-edge-id="edge_contrast"]')).toBeNull();
  expect(container.querySelector('[data-edge-id="edge_talk_host"]')).not.toBeNull();
});
