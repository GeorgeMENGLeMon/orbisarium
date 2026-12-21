import { workbenchApi, workbenchCommand } from "../../api/workbench";

export type ChannelStatusV2 = "verified" | "unverified" | "blocked";
export type ChannelKindV2 =
  | "rss"
  | "atom"
  | "arxiv"
  | "github_release"
  | "openalex"
  | "website"
  | "blog"
  | "scholar"
  | "social"
  | "clip_origin";
export type RefreshableChannelKind = "rss" | "atom" | "arxiv" | "github_release" | "openalex";
export type StreamTrackV2 =
  | "trusted_primary"
  | "breaking_cross_source"
  | "learning_course"
  | "exploration_counterexample";
export type InteractionActionV2 =
  | "save"
  | "unsave"
  | "annotate"
  | "boost"
  | "mute"
  | "skip"
  | "follow"
  | "unfollow";

export type SourceChannelV2 = {
  id: string;
  entityId: string;
  entityName: string;
  channelKind: ChannelKindV2;
  sourceRole: string;
  url: string;
  canonicalUrl: string;
  channelStatus: ChannelStatusV2;
  captureMode: string;
  verificationStatus: "verified_identity" | "unverified" | "snapshot_only";
  etag?: string | null;
  lastModified?: string | null;
  lastCheckedAt: string | null;
  lastError: string | null;
  note?: string | null;
  documentCount: number;
};

export type SourcesV2Response = {
  schemaVersion: string;
  channels: SourceChannelV2[];
  counts: {
    total: number;
    verified: number;
    unverified: number;
    blocked: number;
  };
};

export type RefreshV2Request = {
  channelIds?: string[];
  kinds?: RefreshableChannelKind[];
  maxPerChannel?: number;
};

export type RevisedVersionNotice = {
  documentId: string;
  canonicalUrl: string;
  title: string;
  fromVersion: number;
  toVersion: number;
  versionId: string;
  diffSummary: string;
};

export type ChannelRefreshResult = {
  channelId: string;
  channelKind: string;
  status: "ok" | "not_modified" | "rate_limited" | "blocked" | "skipped" | "error";
  channelStatus: ChannelStatusV2;
  fetched: number;
  revised: number;
  unchanged: number;
  proposalsCreated: number;
  error: string | null;
};

export type RefreshReceiptV2 = {
  runId: string;
  checkedAt: string;
  newDocuments: number;
  updatedVersions: RevisedVersionNotice[];
  skippedUnchanged: number;
  proposalsCreated: number;
  channelResults: ChannelRefreshResult[];
};

export type ClipIngestRequest = {
  url: string;
  title: string;
  body: string;
  platform: "zhihu" | "x" | "wechat" | "web" | "other";
  author?: string | null;
  tags?: string[];
};

export type ExtractedPublicLink = {
  url: string;
  kind: string;
  alreadyInLibrary: boolean;
};

export type MentionedEntity = {
  entityId: string;
  name: string;
  matchReason: string;
};

export type ClipIngestReceipt = {
  documentId: string;
  canonicalUrl: string;
  versionId: string;
  versionNum: number;
  dedupStatus: "created" | "revised" | "unchanged";
  diffSummary: string | null;
  privacyScope: "private";
  externalModelAllowed: false;
  extractedPublicLinks: ExtractedPublicLink[];
  mentionedEntities: MentionedEntity[];
};

export type V2DocumentItem = {
  documentId: string;
  canonicalUrl: string;
  sourceKind: string;
  privacyScope: "public" | "private";
  channelId: string | null;
  channelStatus: ChannelStatusV2;
  versionId: string;
  versionNum: number;
  title: string;
  author: string | null;
  publishedAt: string | null;
  fetchedAt: string;
  contentSha256: string;
  diffSummary: string | null;
  body: string;
  track: StreamTrackV2;
  featureSummary?: {
    trustRank: number;
    indepSources: number;
    discrepancy: number;
    ageDecay: number;
  };
};

export type V2FtsMatch = {
  documentId: string;
  versionId: string;
  privacyScope: "public" | "private";
  title: string;
  author: string | null;
  snippet: string;
  rank: number;
};

export type V2DocumentsResponse = {
  query: string;
  mode: "list" | "fts5";
  total: number;
  documents?: V2DocumentItem[];
  matches?: V2FtsMatch[];
};

export type InteractionV2Receipt = {
  interactionId: string;
  action: InteractionActionV2;
  documentId: string | null;
  versionId: string | null;
  entityId: string | null;
  createdAt: string;
  totalInteractions: number;
  rerankerReadyThreshold: number;
  rerankerReady: boolean;
};

export type InteractionsSummaryV2 = {
  totalInteractions: number;
  rerankerReadyThreshold: number;
  rerankerReady: boolean;
  byAction: Record<string, number>;
  recent: {
    id: string;
    action: InteractionActionV2;
    documentId: string | null;
    entityId: string | null;
    createdAt: string;
  }[];
};

export async function getSourcesV2(kind?: ChannelKindV2): Promise<SourcesV2Response> {
  const qs = kind ? `?kind=${encodeURIComponent(kind)}` : "";
  return (await workbenchApi.detail(
    `workbench/reading-stream/sources/v2${qs}`,
  )) as unknown as SourcesV2Response;
}

export function refreshSourcesV2(payload: RefreshV2Request): Promise<RefreshReceiptV2> {
  return workbenchCommand("/reading-stream/sources/v2/refresh", "POST", payload);
}

export function ingestLocalClip(payload: ClipIngestRequest): Promise<ClipIngestReceipt> {
  return workbenchCommand("/reading-stream/ingest/clip", "POST", payload);
}

export async function getV2Documents(params?: {
  q?: string;
  includePrivate?: boolean;
  limit?: number;
}): Promise<V2DocumentsResponse> {
  const qs = new URLSearchParams();
  if (params?.q) qs.set("q", params.q);
  if (params?.includePrivate === false) qs.set("include_private", "false");
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return (await workbenchApi.detail(
    `workbench/reading-stream/v2/documents${suffix}`,
  )) as unknown as V2DocumentsResponse;
}

export function recordInteractionV2(payload: {
  action: InteractionActionV2;
  documentId?: string | null;
  versionId?: string | null;
  entityId?: string | null;
  snapshotId?: string | null;
  context?: Record<string, unknown>;
}): Promise<InteractionV2Receipt> {
  return workbenchCommand("/reading-stream/v2/interactions", "POST", payload);
}

export async function getInteractionsV2(): Promise<InteractionsSummaryV2> {
  return (await workbenchApi.detail(
    "workbench/reading-stream/v2/interactions",
  )) as unknown as InteractionsSummaryV2;
}
