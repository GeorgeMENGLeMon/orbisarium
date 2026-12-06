import type { CollectionClient, CollectionSnapshot } from "./collectionTypes";

export type Entity = { id: string; name: string; kind: string; role?: string };
export type ReadingState = { read: boolean; saved: boolean; position: number };
export type Entry = {
  id: string;
  dataKind: "real" | "demo";
  title: string;
  author: string | null;
  sourceUrl: string | null;
  sourceLabel: string;
  sourceId: string | null;
  documentId: string;
  versionId: string;
  legacyDocumentId?: string | null;
  publishedAt: string | null;
  capturedAt: string | null;
  origin: string;
  entities: Entity[];
  state: ReadingState;
  analysis: { text: string; versionId: string; contentHash: string } | null;
};
export type ReaderEntry = Entry & {
  body: string | null;
  bodyStatus: "available" | "missing";
  contentHash: string | null;
  bodyHash: string | null;
};
export type EvidenceReport = {
  eventId: string;
  versionId: string;
  contentHash: string | null;
  bodyStatus: "available" | "missing";
  sourceUrl: string | null;
  sourceLabel: string;
  capturedAt: string | null;
  publishedAt: string | null;
  excerpt: string | null;
  status: "source_bound" | "unavailable";
  claims: {
    id: string;
    claimText: string;
    quoteText: string | null;
    sourceUrl: string;
    confidence: number;
    verification: "source_bound";
  }[];
};
export type TargetProfile = {
  identity: {
    id: string;
    name: string;
    kind: string;
    canonicalUrl: string | null;
  };
  topics: string[];
  whyTracked: string | null;
  channels: {
    type: string;
    url: string;
    status: string;
    lastSuccess?: string | null;
  }[];
  activity: Entry[];
  gaps: string[];
  profileStatus: "profiled" | "partial";
  concepts: ConceptRef[];
  works: LibraryWork[];
  directory: DirectoryMetadata | null;
};
export type ConceptRef = { id: string; name: string; basis: "directory_topic" };
export type DirectoryMetadata = {
  reviewStatus: string;
  checkedOn: string | null;
  autoCapture: "unverified";
  missingChannels: string[];
  questions: string[];
  classificationNotes: string[];
  records: {
    id: string;
    origin?: string;
    discovery_path?: string;
    checked_on?: string;
    activity?: {
      last_visible_update?: string | null;
      manual_access?: string;
      automation_access?: string;
    };
  }[];
};
export type LibraryTarget = Entity & {
  canonicalUrl: string | null;
  concepts: ConceptRef[];
  whyTracked: string | null;
  channels: TargetProfile["channels"];
  workIds: string[];
  directory: DirectoryMetadata;
  activityCount: number;
  lastCapturedAt: string | null;
};
export type LibraryConcept = ConceptRef & {
  kind: "concept";
  targetIds: string[];
  labels: string[];
  targetCount: number;
  workCount: number;
};
export type LibraryWork = {
  id: string;
  name: string;
  kind: "work";
  url: string;
  workType: string;
  relation: "recommended_reading";
  eventId: string | null;
  targetIds: string[];
  conceptIds: string[];
  targetCount: number;
  reviews: { text: string; recordId: string; checkedOn: string | null }[];
};
export type LibraryItem = LibraryTarget | LibraryConcept | LibraryWork;
export type LibraryResult = {
  items: LibraryItem[];
  total: number;
  nextOffset: number | null;
  kinds: string[];
  concepts: LibraryConcept[];
};
export type Annotation = {
  id: string;
  eventId: string;
  documentId: string;
  versionId: string;
  bodyHash: string;
  blockId: string;
  startOffset: number;
  endOffset: number;
  quoteText: string;
  note: string | null;
  createdAt: string;
  updatedAt: string;
};
export type AnnotationInput = Pick<
  Annotation,
  | "versionId"
  | "bodyHash"
  | "blockId"
  | "startOffset"
  | "endOffset"
  | "quoteText"
> & { note?: string | null };
export type AnnotationList = {
  active: Annotation[];
  stale: Annotation[];
  staleCount: number;
};
export type Timeline = {
  items: Entry[];
  total: number;
  selectedId: string | null;
  nextOffset: number | null;
  entities: { id: string; name: string }[];
};
export type Source = {
  id: string;
  name: string;
  url: string;
  status: string;
  last_success: string | null;
  last_attempt?: string;
  result?: string;
};
export type JobResult = {
  name?: string;
  sourceId?: string;
  added?: number;
  updated?: number;
  duplicate?: number;
  failed?: number;
  errors?: string[];
  error?: string;
  url?: string;
  id?: string;
  outcome?: string;
};
export type Job = {
  id: string;
  kind: string;
  status: string;
  payload: { url?: string; question?: string; windowDays?: number; previousRunId?: string | null };
  results: JobResult[];
  updated_at: string;
};
export type StatePatch = Partial<ReadingState> & {
  selected?: boolean;
  versionId?: string;
};
export interface WorkbenchClient {
  collection?: CollectionClient;
  timeline(params: URLSearchParams): Promise<Timeline>;
  reader(id: string): Promise<ReaderEntry>;
  evidence(id: string): Promise<EvidenceReport>;
  targetProfile(id: string): Promise<TargetProfile>;
  library(params: URLSearchParams): Promise<LibraryResult>;
  annotations(id: string): Promise<AnnotationList>;
  createAnnotation(id: string, input: AnnotationInput): Promise<Annotation>;
  updateAnnotation(id: string, note: string | null): Promise<Annotation>;
  deleteAnnotation(id: string): Promise<void>;
  state(id: string, patch: StatePatch): Promise<ReadingState>;
  sources(): Promise<{ items: Source[] }>;
  jobs(): Promise<{ items: Job[] }>;
  importUrl(url: string): Promise<Job>;
  refresh(): Promise<Job>;
  retry(id: string): Promise<Job>;
  detail(path: string): Promise<Record<string, unknown>>;
}
const base = "/api/v1/workbench";
let session: Promise<string> | null = null;
export class RequestError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 403) session = null;
    throw new RequestError(response.status,
      payload?.error?.message || (typeof payload?.detail === "string" && payload.detail) || `Request failed (${response.status})`,
    );
  }
  return payload;
}
let writes: Promise<unknown> = Promise.resolve();
function write<T>(path: string, method: string, body?: unknown, signal?: AbortSignal, keepalive = true): Promise<T> {
  const operation = writes
    .catch(() => {})
    .then(async () => {
      session ??= request<{ token: string }>(`${base}/session`)
        .then((value) => value.token)
        .catch((error) => {
          session = null;
          throw error;
        });
      const token = await session;
      return request<T>(`${base}${path}`, {
        method,
        keepalive,
        signal,
        headers: {
          "Content-Type": "application/json",
          "X-Workbench-Token": token,
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    });
  writes = operation;
  return operation;
}
export { write as workbenchCommand };
export const workbenchApi: WorkbenchClient = {
  collection: {
    async get() {
      try {
        const snapshot = await request<CollectionSnapshot>(`${base}/collection`);
        if (!Array.isArray(snapshot?.articles) || !Array.isArray(snapshot.presets))
          throw new Error("Invalid collection response");
        return snapshot;
      } catch (error) {
        if (error instanceof RequestError && error.status === 404) return null;
        throw error;
      }
    },
    refresh: () => write("/collection/refresh", "POST", {}),
    cancel: () => write("/collection/cancel", "POST", {}),
    toggle: (id, enabled) => write(`/collection/presets/${encodeURIComponent(id)}`, "POST", { enabled }),
  },
  timeline: (params) => request(`${base}/timeline?${params}`),
  reader: (id) => request(`${base}/events/${encodeURIComponent(id)}`),
  evidence: (id) =>
    request(`${base}/events/${encodeURIComponent(id)}/evidence`),
  targetProfile: (id) => request(`${base}/targets/${encodeURIComponent(id)}`),
  library: (params) => request(`${base}/library?${params}`),
  annotations: (id) =>
    request(`${base}/events/${encodeURIComponent(id)}/annotations`),
  createAnnotation: (id, input) =>
    write(`/events/${encodeURIComponent(id)}/annotations`, "POST", input),
  updateAnnotation: (id, note) =>
    write(`/annotations/${encodeURIComponent(id)}`, "PATCH", { note }),
  deleteAnnotation: (id) =>
    write(`/annotations/${encodeURIComponent(id)}`, "DELETE"),
  state: (id, patch) =>
    write(`/events/${encodeURIComponent(id)}/state`, "PATCH", patch),
  sources: () => request(`${base}/sources`),
  jobs: () => request(`${base}/jobs`),
  importUrl: (url) => write("/imports", "POST", { url }),
  refresh: () => write("/refresh", "POST"),
  retry: (id) => write(`/jobs/${encodeURIComponent(id)}/retry`, "POST"),
  detail: (path) => request(`/api/v1/${path}`),
};
export function dateLabel(value: string | null | undefined) {
  if (!value) return "Unknown";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Unknown"
    : new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Shanghai",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(date);
}

export function countLabel(count: number, singular: string, plural = `${singular}s`) {
  return `${count} ${count === 1 ? singular : plural}`;
}
