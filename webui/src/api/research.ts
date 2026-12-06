import type {
  AssertionView,
  EntitySnapshot,
  EntityRelationView,
  EvidenceReference,
  LocalNeighborhood,
  SearchResponse,
  SignalView,
  SourceRef,
} from "../../../docs/contracts/ui-read-model-v0.1";

export type {
  AssertionView,
  EntitySnapshot,
  EntityRelationView,
  EvidenceReference,
  LocalNeighborhood,
  SearchResponse,
  SignalView,
  SourceRef,
};
export type {
  ObjectRef,
  KnownDate,
  NavigationAction,
  SearchResult,
} from "../../../docs/contracts/ui-read-model-v0.1";
export type DocumentVersion = {
  id: string;
  documentId: string;
  contentHash: string;
  body: string | null;
  excerpt?: string | null;
  omissionReason?: string;
  sourceUrl?: string | null;
  bodyStatus?: string;
  provenance?: SourceRef[];
};
export interface ResearchClient {
  readonly dataset: "grounded" | "synthetic";
  search(
    query: string,
    intent?: "library" | "graph_find",
    signal?: AbortSignal,
  ): Promise<SearchResponse>;
  snapshot(id: string, signal?: AbortSignal): Promise<EntitySnapshot>;
  neighborhood(
    id: string,
    history?: boolean,
    signal?: AbortSignal,
  ): Promise<LocalNeighborhood>;
  relation(id: string, signal?: AbortSignal): Promise<EntityRelationView>;
  assertion(
    id: string,
    revision: number,
    signal?: AbortSignal,
  ): Promise<AssertionView>;
  evidence(id: string, signal?: AbortSignal): Promise<EvidenceReference>;
  signals(id: string, signal?: AbortSignal): Promise<SignalView[]>;
  signal(id: string, signal?: AbortSignal): Promise<SignalView>;
  document(id: string, signal?: AbortSignal): Promise<DocumentVersion>;
  repository(id: string, signal?: AbortSignal): Promise<SourceRef>;
  source(
    ref: SourceRef,
    signal?: AbortSignal,
  ): Promise<{ ref: SourceRef; value: unknown }>;
}

export function createResearchClient(
  dataset: ResearchClient["dataset"] = "grounded",
  namespace = "/api/v1/research",
): ResearchClient {
  const base = `${namespace}/${dataset}`;
  async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
    const response = await fetch(base + path, { signal });
    const payload = await response.json().catch(() => null);
    if (!response.ok)
      throw new Error(
        payload?.error?.message || `Research unavailable (${response.status})`,
      );
    if (
      response.headers.get("x-research-dataset") !== dataset ||
      response.headers.get("x-read-contract") !== "ui-read.v0.1"
    )
      throw new Error(
        "Research dataset or read-contract mismatch; response rejected",
      );
    return payload;
  }
  const id = encodeURIComponent;
  return {
    dataset,
    search: (query, intent = "library", signal) =>
      get(
        `/search?${new URLSearchParams({ query, intent, limit: "50" })}`,
        signal,
      ),
    snapshot: (value, signal) => get(`/entities/${id(value)}/snapshot`, signal),
    neighborhood: (value, history = false, signal) =>
      get(
        `/entities/${id(value)}/neighborhood?include_history=${history}`,
        signal,
      ),
    relation: (value, signal) => get(`/relations/${id(value)}`, signal),
    assertion: (value, revision, signal) =>
      get(`/assertions/${id(value)}/revisions/${revision}`, signal),
    evidence: (value, signal) => get(`/evidence/${id(value)}`, signal),
    signals: (value, signal) => get(`/signals?entity_id=${id(value)}`, signal),
    signal: (value, signal) => get(`/signals/${id(value)}`, signal),
    document: (value, signal) => get(`/document-versions/${id(value)}`, signal),
    repository: (value, signal) =>
      get(`/repository-documents/${id(value)}`, signal),
    source: (ref, signal) =>
      get(
        `/sources/resolve?${new URLSearchParams({ record: ref.record, path: ref.path })}`,
        signal,
      ),
  };
}
export const researchApi = createResearchClient();
export const localResearchApi = createResearchClient("grounded", "/api/v1/workbench/research");
export async function resolveLocalArticle(documentId: string): Promise<{eventId: string; documentId: string; versionId: string}> {
  const response = await fetch("/api/v1/workbench/research/grounded/documents/" + encodeURIComponent(documentId) + "/event");
  const value = await response.json().catch(() => null);
  if (!response.ok || response.headers.get("x-research-store") !== "workbench" ||
      response.headers.get("x-read-contract") !== "ui-read.v0.1" || value?.documentId !== documentId ||
      typeof value?.eventId !== "string" || typeof value?.versionId !== "string")
    throw new Error("The related article is unavailable in this local Library.");
  return value;
}

export function safeExternalUrl(
  value: string | null | undefined,
): string | undefined {
  try {
    const url = new URL(value || "");
    return ["https:", "http:"].includes(url.protocol) &&
      !url.username &&
      !url.password
      ? url.href
      : undefined;
  } catch {
    return undefined;
  }
}
