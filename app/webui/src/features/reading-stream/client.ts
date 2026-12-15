import { RequestError, workbenchApi, workbenchCommand } from "../../api/workbench";

export type StreamCitation = { itemId: string; versionId: string; quote: string; sectionId: string; label: string };
export type FocusedDiagramNode = {
  tag: "figure"|"div"|"span"|"ol"|"li"|"dl"|"dt"|"dd"|"p";
  classes: string[]; children: (FocusedDiagramNode | string)[];
};
export type FocusedImage = { sourceUrl: string; alt: string; assetId: string | null; variantUrl?: string };
export type FocusedBlock = { start: number; end: number } & (
  | { kind: "images"; images: FocusedImage[]; cover?: boolean; captionLine?: number }
  | { kind: "diagram"; label: string; tree: FocusedDiagramNode }
  | { kind: "textFigure"; captionLine: number }
);
export type WorkspaceInfo = {
  mode: "workspace" | "demo";
  sourceRoot?: string;
  overlayRoot?: string;
  readOnlySource: boolean;
  totalItems: number;
  publicItems: number;
  privateItems: number;
  sourceAtlasCount: number;
  sourceAtlasNotesCount: number;
  presetCount: number;
};
export type WorkspacePreset = {
  id: string;
  name: string;
  url: string;
  enabled: boolean;
  kind: string;
  lastReceipt?: {
    preset_id: string;
    status: string;
    checked_at: string;
    fetched_count: number;
    skipped_count: number;
    error_message: string | null;
  } | null;
};
export type WorkspaceRefreshReceipt = {
  status: "updated" | "unchanged" | "error";
  checkedAt: string;
  fetchedCount: number;
  skippedExistingCount: number;
  failedCount: number;
  newItemIds: string[];
  results: {
    presetId: string;
    name: string;
    status: string;
    fetched: number;
    skippedExisting: number;
    error: string | null;
  }[];
};
export type StreamItem = {
  id: string; versionId: string; kind: "original" | "paper" | "report" | "idea";
  publisher: string; title: string; url: string | null; publishedAt: string | null;
  author: string | null; avatarUrl: string | null; versionLabel?: string;
  sourceOrganizationId?: string;
  privacyScope?: "public" | "private";
  origin?: string;
  sectionsLoaded?: boolean;
  publisherPresentation?: {heroUrl?:string; heroAlt?:string; snapshotUrl?:string};
  focusedMedia?: { versionId: string; sections: Record<string, FocusedBlock[]> };
  sections: {id:string; heading:string; body:string}[]; citations: StreamCitation[];
};
export type StreamState = {
  revealedIds: string[]; savedIds: string[]; readIds: string[]; hand: "left" | "right";
  bookmarks: {itemId:string; versionId:string; sectionId:string}[];
  notes: {itemId:string; versionId:string; text:string}[];
};
export type AgentModelOption = {
  id: string;
  label: string;
  badge: string;
  mode: "local" | "openai";
  model: string | null;
  available: boolean;
  description: string;
};
export type KernelScoreItem = {
  itemId: string;
  versionId: string;
  title: string;
  publisher: string;
  kind: string;
  probability: number;
  tier: "hot" | "warm" | "cold";
  reheatCandidate: boolean;
  dimensions: {
    independence: number;
    relevance: number;
    discrepancy: number;
    bridge: number;
    decayCost: number;
  };
  summary: string;
};
export type KernelScoreReport = {
  referenceDay: string;
  thresholds: { hot: number; cold: number };
  counts: { hot: number; warm: number; cold: number };
  items: KernelScoreItem[];
};
export type EntityGraphNode = {
  id: string;
  label: string;
  kind: string;
  subtitle?: string;
  versionId?: string;
  url?: string | null;
  avatarUrl?: string | null;
  watched?: boolean;
  citations?: StreamCitation[];
  origin?: string | null;
  checkedOn?: string | null;
  channels?: {
    id?: string;
    kind: string;
    url: string;
    evidenceUrl?: string | null;
    sourceRole?: string;
    sourceRoleLabel?: string;
    captureStatus?: LibraryCaptureStatus;
    verificationStatus?: LibraryVerificationStatus;
    note?: string | null;
  }[];
  activity?: { title: string; url: string; publishedAt: string }[];
  missingChannels?: string[];
  kernelScore?: number | null;
  tier?: "hot" | "warm" | "cold" | null;
  kernelSummary?: string | null;
};
export type EntityGraphEdge = {
  id: string;
  source: string;
  target: string;
  kind: string;
  relationType?: string;
  epistemic: "supported" | "inference" | "semantic" | "candidate" | "hypothesis";
  perspectives: string[];
  label: string;
  note?: string;
  sourceUrl?: string | null;
  checkedOn?: string | null;
  isCollaboration?: boolean;
  citation: StreamCitation | null;
};
export type EntityGraphPayload = {
  contractVersion: string;
  defaultCenterId: string;
  perspectives: { id: string; label: string }[];
  nodes: EntityGraphNode[];
  edges: EntityGraphEdge[];
  kernelScores: KernelScoreReport;
};
export type ToolCatalogPayload = {
  tools: { name: string; label: string; description: string; mutates_facts: boolean; requires_version_lock: boolean }[];
  budget: { spentUsd: number; limitUsd: number; remainingUsd: number; pending: boolean; calls: number; failClosedLocked: boolean };
};
export type RevisionDemoResult = {
  action: "simulate" | "reset";
  itemId: string;
  title: string;
  previousVersionId: string;
  currentVersionId: string;
  revised: boolean;
  activeAnnotations: number;
  staleAnnotations: number;
  staleGuardStatus: number;
  message: string;
};
export type StreamData = {
  assistedSearchAvailable?: boolean;
  assistedSearchProvider?: "openai" | "ollama" | null;
  agentModels?: AgentModelOption[];
  defaultAgentModel?: string;
  kernelScores?: KernelScoreReport;
  workspace?: WorkspaceInfo;
  items: StreamItem[]; state: StreamState;
  graph: {nodes:{id:string; label:string; kind:string; entityType?:"organization"; url?:string; avatarUrl?:string|null}[]; edges:{source:string; target:string; kind:string; label:string; citation:StreamCitation | null}[]};
};
export type StreamAction = {
  type: "reveal"|"read"|"save"|"bookmark"|"hand"|"note"; itemId?:string; versionId?:string; sectionId?:string; value?:boolean|string;
};
export async function getStream():Promise<StreamData> {
  return await workbenchApi.detail("workbench/reading-stream") as unknown as StreamData;
}
export async function getStreamItem(itemId: string, versionId?: string): Promise<StreamItem> {
  const qs = versionId ? `?version=${encodeURIComponent(versionId)}` : "";
  return await workbenchApi.detail(`workbench/reading-stream/items/${encodeURIComponent(itemId)}${qs}`) as unknown as StreamItem;
}
export async function getEntityGraph(center?: string): Promise<EntityGraphPayload> {
  const qs = center ? `?center=${encodeURIComponent(center)}` : "";
  return await workbenchApi.detail(`workbench/reading-stream/entity-graph${qs}`) as unknown as EntityGraphPayload;
}
export async function getWorkspacePresets(): Promise<{ presets: WorkspacePreset[] }> {
  return await workbenchApi.detail("workbench/reading-stream/sources/presets") as unknown as { presets: WorkspacePreset[] };
}
export function refreshWorkspaceSources(presetId?: string, maxArticles = 3): Promise<WorkspaceRefreshReceipt> {
  return workbenchCommand("/reading-stream/sources/refresh", "POST", {
    presetId: presetId || null,
    maxArticles,
  });
}
export async function getToolCatalog(): Promise<ToolCatalogPayload> {
  return await workbenchApi.detail("workbench/reading-stream/tools/catalog") as unknown as ToolCatalogPayload;
}
export function runRevisionDemo(action: "simulate" | "reset", itemId?: string): Promise<RevisionDemoResult> {
  return workbenchCommand("/reading-stream/demo/revision", "POST", itemId ? { action, itemId } : { action });
}
export function act(action:StreamAction):Promise<{state:StreamState}> {
  return workbenchCommand("/reading-stream/actions", "POST", action);
}

export type LibraryChannelKind = "website" | "blog" | "x" | "scholar" | "github" | "rss" | "other";
export type LibraryCaptureStatus = "unverified" | "rss_verified" | "rate_limited" | "manual_only";
export type LibraryVerificationStatus = "verified_identity" | "unverified" | "snapshot_only";
export type LibraryChannel = {
  id: string;
  kind: LibraryChannelKind;
  url: string;
  evidenceUrl: string | null;
  sourceRole?: string;
  sourceRoleLabel?: string;
  captureStatus?: LibraryCaptureStatus;
  verificationStatus?: LibraryVerificationStatus;
  checkedOn?: string | null;
  note?: string | null;
  dedupCanonicalUrl?: string | null;
  dedupCanonicalDomain?: string | null;
};
export type LibraryDossierAffiliation = {
  institution: string;
  role: string;
  status: "current_reported" | "historical" | "parallel_unconfirmed" | string;
  sourceUrl: string;
  asOfDate?: string | null;
  checkedOn?: string | null;
  note?: string | null;
};
export type LibraryDossierReadingStep = {
  id: string;
  order: number;
  title: string;
  url: string | null;
  why: string;
  scopeNote?: string | null;
  completed: boolean;
};
export type LibraryDossierRelation = {
  id: string;
  otherProfileId: string;
  otherName: string;
  direction: "outbound" | "inbound" | "bidirectional";
  relationType: string;
  epistemic: "supported" | "inference";
  label: string;
  note: string;
  sourceUrl: string | null;
  checkedOn: string | null;
  isCollaboration?: boolean;
};
export type LibraryDossier = {
  aliases: string[];
  scholarId?: string | null;
  checkedOn?: string | null;
  identityBoundary?: string;
  disambiguation?: string | null;
  distinguishedFrom: { profileId: string; name: string; reason: string }[];
  affiliations: LibraryDossierAffiliation[];
  citationSnapshot?: {
    capturedOn: string;
    sourceUrl: string;
    status: string;
    note: string;
    entries: { title: string; citations: number; note: string }[];
  } | null;
  researchThreads: {
    period: string;
    title: string;
    summary: string;
    links: { label: string; url: string }[];
  }[];
  readingOrder: LibraryDossierReadingStep[];
  openQuestions: string[];
  watchSignals: string[];
  relations: LibraryDossierRelation[];
  sourceAtlasFile?: string | null;
};
export type LibraryActivity = { title: string; url: string; publishedAt: string; channelId: string; sourceUrl: string; discoveredAt?: string };
export type LibraryProfile = {
  id: string; name: string; kind: "person" | "organization";
  channels: LibraryChannel[]; activity: LibraryActivity[]; origin: "observatory" | "manual"; checkedOn: string | null;
  refreshFeedUrl?: string;
  status?: string;
  autoCapture?: string;
  why?: string | null;
  topics?: string[];
  atlasKind?: string | null;
  linkedNoteItemId?: string | null;
  dossier?: LibraryDossier | null;
};
export type LibraryRefresh = { status: "updated" | "unchanged"; checkedAt: string; newUrls: string[]; profile: LibraryProfile };
export type LibraryCatalog = { profiles: LibraryProfile[]; candidates: LibraryProfile[]; replay?: boolean };
const libraryPath = "/reading-stream/library";
export async function getLibrary(): Promise<LibraryCatalog> {
  return await workbenchApi.detail("workbench" + libraryPath) as unknown as LibraryCatalog;
}
export function addLibraryProfile(input: {candidateId: string} | Pick<LibraryProfile,"name"|"kind">): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath, "POST", input);
}
export function addLibraryChannel(profileId: string, input: Pick<LibraryChannel,"kind"|"url">): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath + "/" + encodeURIComponent(profileId) + "/channels", "POST", input);
}
export function removeLibraryChannel(profileId: string, channelId: string): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath + "/" + encodeURIComponent(profileId) + "/channels/" + encodeURIComponent(channelId), "DELETE");
}
export function refreshLibraryProfile(profileId: string): Promise<LibraryRefresh> {
  return workbenchCommand(libraryPath + "/" + encodeURIComponent(profileId) + "/refresh", "POST", undefined, undefined, false);
}
export function resetLibraryReplay(): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath + "/replay/reset", "POST");
}

export type ReadingStreamPageRef = { itemId: string; versionId: string };
export type ReadingStreamContextPage = ReadingStreamPageRef & Pick<StreamItem, "title" | "kind" | "publisher" | "url">;
export type ReadingStreamContextRequest = { active: ReadingStreamPageRef; open: ReadingStreamPageRef[]; includeOpen: boolean };
export type ReadingStreamContext = { active: ReadingStreamContextPage; open: ReadingStreamContextPage[]; includeOpen: boolean };

export async function requestReadingStreamContext(input: ReadingStreamContextRequest): Promise<ReadingStreamContext> {
  if (input.includeOpen !== true && input.open.length) {
    throw new RequestError(422, "Open pages require explicit consent");
  }
  // Structural typing permits richer objects; only identities belong on the wire.
  const ref = ({ itemId, versionId }: ReadingStreamPageRef) => ({ itemId, versionId });
  return workbenchCommand("/reading-stream/context", "POST", {
    active: ref(input.active), open: input.open.map(ref), includeOpen: input.includeOpen,
  });
}
