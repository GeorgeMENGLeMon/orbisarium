import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import fixtureData from "./fixtures/step1StreamSourcesFixture.json";
import type {
  ClipIngestReceipt,
  RefreshReceiptV2,
  SourceChannelV2,
  V2DocumentItem,
} from "./collectorV2Client";
import LocalClipModal from "./LocalClipModal";
import StreamSourcesView from "./StreamSourcesView";

const v2Mocks = vi.hoisted(() => ({
  getSourcesV2: vi.fn(),
  refreshSourcesV2: vi.fn(),
  ingestLocalClip: vi.fn(),
  getV2Documents: vi.fn(),
  recordInteractionV2: vi.fn(),
  getInteractionsV2: vi.fn(),
}));

vi.mock("./collectorV2Client", () => v2Mocks);

const sampleChannels = fixtureData.channels as SourceChannelV2[];
const sampleDocuments = fixtureData.documents as V2DocumentItem[];

beforeEach(() => {
  vi.resetAllMocks();
  v2Mocks.getSourcesV2.mockResolvedValue({
    schemaVersion: fixtureData.schemaVersion,
    channels: sampleChannels,
    counts: {
      total: sampleChannels.length,
      verified: sampleChannels.filter(c => c.channelStatus === "verified").length,
      unverified: sampleChannels.filter(c => c.channelStatus === "unverified").length,
      blocked: sampleChannels.filter(c => c.channelStatus === "blocked").length,
    },
  });
  v2Mocks.getV2Documents.mockResolvedValue({
    query: "",
    mode: "list",
    total: sampleDocuments.length,
    documents: sampleDocuments,
  });
  v2Mocks.getInteractionsV2.mockResolvedValue({
    totalInteractions: 12,
    rerankerReadyThreshold: 300,
    rerankerReady: false,
    byAction: { save: 8, boost: 4 },
    recent: [],
  });
});

it("validates the Step 1 sanitized fixture covers all 4 tracks, V1->V2 revision, private clip, and 3 channel states", () => {
  const tracks = new Set(sampleDocuments.map(d => d.track));
  expect(tracks).toEqual(
    new Set([
      "trusted_primary",
      "breaking_cross_source",
      "learning_course",
      "exploration_counterexample",
    ]),
  );
  expect(sampleDocuments.some(d => d.versionNum === 2 && Boolean(d.diffSummary))).toBe(true);
  expect(sampleDocuments.some(d => d.sourceKind === "clip" && d.privacyScope === "private")).toBe(true);

  const states = new Set(sampleChannels.map(c => c.channelStatus));
  expect(states).toEqual(new Set(["verified", "unverified", "blocked"]));
});

it("renders 3-status channels, runs manual refresh, and surfaces V1->V2 revision diff and rate-limit warnings", async () => {
  const user = userEvent.setup();
  const refreshReceipt: RefreshReceiptV2 = {
    runId: "ref_test_001",
    checkedAt: "2026-12-21T09:00:00Z",
    newDocuments: 1,
    updatedVersions: [
      {
        documentId: "doc_counter_world_v2",
        canonicalUrl: "https://arxiv.org/abs/2501.01234",
        title: "World Models for Manipulation",
        fromVersion: 1,
        toVersion: 2,
        versionId: "ver_doc_counter_world_v2_v2_bbbb2222",
        diffSummary: "+1 段新增（消融反例）",
      },
    ],
    skippedUnchanged: 2,
    proposalsCreated: 1,
    channelResults: [
      {
        channelId: "ch_arxiv_cs_ai",
        channelKind: "arxiv",
        status: "ok",
        channelStatus: "verified",
        fetched: 1,
        revised: 1,
        unchanged: 0,
        proposalsCreated: 0,
        error: null,
      },
      {
        channelId: "ch_scholar_song_han",
        channelKind: "scholar",
        status: "rate_limited",
        channelStatus: "blocked",
        fetched: 0,
        revised: 0,
        unchanged: 0,
        proposalsCreated: 0,
        error: "HTTP 429 rate-limited",
      },
    ],
  };
  v2Mocks.refreshSourcesV2.mockResolvedValue(refreshReceipt);

  render(<StreamSourcesView onClose={vi.fn()} />);

  const view = await screen.findByTestId("stream-sources-view");
  expect(view).toHaveTextContent("Schema v2.0");
  expect(screen.getByTestId("v2-channel-ch_lilian_weng")).toHaveTextContent("已验证 verified");
  expect(screen.getByTestId("v2-channel-ch_arxiv_cs_ai")).toHaveTextContent("未验证 unverified");
  expect(screen.getByTestId("v2-channel-ch_scholar_song_han")).toHaveTextContent("受限 / 限流 blocked");

  await user.click(screen.getByTestId("refresh-filtered-sources-btn"));
  expect(v2Mocks.refreshSourcesV2).toHaveBeenCalledOnce();

  const receiptCard = await screen.findByTestId("v2-refresh-receipt");
  expect(receiptCard).toHaveTextContent("新增 1 篇 · 换版 1 篇");
  expect(receiptCard).toHaveTextContent("v1 → v2");
  expect(receiptCard).toHaveTextContent("+1 段新增（消融反例）");
  expect(receiptCard).toHaveTextContent("HTTP 429 rate-limited");
});

it("filters V2 documents by 4 tracks, runs local FTS5 search, and records boost feedback toward 300-interaction threshold", async () => {
  const user = userEvent.setup();
  v2Mocks.recordInteractionV2.mockResolvedValue({
    interactionId: "int_boost_1",
    action: "boost",
    documentId: "doc_course_efficientml",
    versionId: "ver_doc_course_efficientml_v1_cccc3333",
    entityId: null,
    createdAt: "2026-12-21T09:10:00Z",
    totalInteractions: 13,
    rerankerReadyThreshold: 300,
    rerankerReady: false,
  });

  render(<StreamSourcesView onClose={vi.fn()} />);
  await screen.findByTestId("v2-doc-doc_course_efficientml");

  // Filter to Learning Course track
  await user.click(screen.getByTestId("track-filter-learning_course"));
  expect(screen.getByTestId("v2-doc-doc_course_efficientml")).toBeVisible();
  expect(screen.queryByTestId("v2-doc-doc_trusted_vllm")).not.toBeInTheDocument();

  // Record boost interaction -> updates 12/300 -> 13/300
  expect(screen.getByTestId("v2-interaction-progress")).toHaveTextContent("12 / 300");
  await user.click(
    screen.getByRole("button", {
      name: "提升信号：MIT 6.5940 EfficientML Course & Quantization Tutorial",
    }),
  );
  expect(v2Mocks.recordInteractionV2).toHaveBeenCalledWith(
    expect.objectContaining({
      action: "boost",
      documentId: "doc_course_efficientml",
      versionId: "ver_doc_course_efficientml_v1_cccc3333",
    }),
  );
  expect(screen.getByTestId("v2-interaction-progress")).toHaveTextContent("13 / 300");

  // Filter to exploration_counterexample track -> shows V2 revised badge + diff summary
  await user.click(screen.getByTestId("track-filter-exploration_counterexample"));
  const v2Card = screen.getByTestId("v2-doc-doc_counter_world_v2");
  expect(within(v2Card).getByTestId("v2-revised-badge")).toHaveTextContent("v2 已换版");
  expect(v2Card).toHaveTextContent("换版差异：");

  // Run local FTS5 search
  v2Mocks.getV2Documents.mockResolvedValueOnce({
    query: "quantization",
    mode: "fts5",
    total: 1,
    matches: [
      {
        documentId: "doc_clip_zhihu_1",
        versionId: "ver_doc_clip_zhihu_1_v1_eeee5555",
        privacyScope: "private",
        title: "知乎剪藏：世界模型与量化实践观察",
        author: "本地剪藏摘录",
        snippet: "...与[量化]实践观察...",
        rank: -1.5,
      },
    ],
  });
  await user.type(screen.getByRole("searchbox", { name: "FTS5 全文检索" }), "quantization");
  await user.click(screen.getByRole("button", { name: "检索" }));
  const ftsBox = await screen.findByTestId("v2-fts-results");
  expect(ftsBox).toHaveTextContent("FTS5 命中 1 条记录");
  expect(ftsBox).toHaveTextContent("仅本地");
});

it("enforces private-only warning in LocalClipModal and surfaces extracted public links and entity mentions", async () => {
  const user = userEvent.setup();
  const onDraftPublicUrl = vi.fn();
  const onOpenEntity = vi.fn();
  const clipReceipt: ClipIngestReceipt = {
    documentId: "doc_clip_new",
    canonicalUrl: "https://zhuanlan.zhihu.com/p/556677",
    versionId: "ver_doc_clip_new_v1_12345678",
    versionNum: 1,
    dedupStatus: "created",
    diffSummary: null,
    privacyScope: "private",
    externalModelAllowed: false,
    extractedPublicLinks: [
      { url: "https://arxiv.org/abs/2501.01234", kind: "arxiv", alreadyInLibrary: false },
    ],
    mentionedEntities: [
      { entityId: "person_yann_lecun", name: "Yann LeCun", matchReason: "alias_mention:Yann LeCun" },
    ],
  };
  v2Mocks.ingestLocalClip.mockResolvedValue(clipReceipt);

  render(
    <LocalClipModal
      onClose={vi.fn()}
      onDraftPublicUrl={onDraftPublicUrl}
      onOpenEntity={onOpenEntity}
    />,
  );

  expect(screen.getByTestId("clip-privacy-notice")).toHaveTextContent("privacy_scope=private");
  expect(screen.getByTestId("clip-privacy-notice")).toHaveTextContent("HTTP 403");

  await user.type(screen.getByLabelText("原文 URL"), "https://zhuanlan.zhihu.com/p/556677");
  await user.type(screen.getByLabelText("标题"), "知乎讨论：JEPA 与机器人控制");
  await user.type(
    screen.getByLabelText(/剪藏正文/),
    "文中附了 https://arxiv.org/abs/2501.01234 并提及 Yann LeCun。",
  );
  await user.click(screen.getByTestId("clip-submit-btn"));

  const receiptEl = await screen.findByTestId("clip-receipt");
  expect(receiptEl).toHaveTextContent("仅本地 private · 外部模型禁用");
  expect(receiptEl).toHaveTextContent("https://arxiv.org/abs/2501.01234");

  await user.click(within(receiptEl).getByRole("button", { name: /转入 Observatory 建档/ }));
  expect(onDraftPublicUrl).toHaveBeenCalledWith("https://arxiv.org/abs/2501.01234");

  await user.click(within(receiptEl).getByRole("button", { name: /Yann LeCun/ }));
  expect(onOpenEntity).toHaveBeenCalledWith("person_yann_lecun");
});
