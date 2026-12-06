import { RequestError, workbenchCommand, type Job } from "./workbench";
import type { ObjectRef, SourceRef } from "./research";

export type InvestigationInput = {question: string; windowDays: number; previousRunId: string | null};
export type DiscoveryCapabilities = {
  enabled: boolean; readerHandoff?: boolean; runtime: string; model: string; reasoningEffort: string;
  automaticScheduling: boolean; maxBusinessCalls: number; maxPublicCaptures: number; timeoutSeconds: number;
};
export type ResearchDraft = {
  text: string; objectRefs: ObjectRef[]; evidenceIds: string[]; sourceRefs: SourceRef[];
};
export type ProposalDecision = {state: string; canonicalMutation: boolean};
export type ResearchProposal = {
  id: string; kind: string; state?: string; status?: string; reviewHash: string; decision: ProposalDecision | null;
  draft: ResearchDraft & {rationale: string; falsification?: string | null;
    nextInvestigation?: string | null; answerCriteria?: string | null};
};
export type ResearchMaterial = {
  id: string; runId: string; eventId: string; object: ObjectRef; documentVersionId: string;
  sourceRefs: SourceRef[]; sourceUrl: string; capturedAt: string; publishedAt: string | null;
  title?: string | null; inheritedFromRunId?: string;
};
export type MaterialPage = {versionId: string; documentId: string; contentHash: string; text: string;
  title?: string | null;
  offset: number; nextOffset: number | null; totalCharacters: number; sourceUrl: string; verification: string};
export type Investigation = Omit<Job, "payload"> & {
  created_at: string; payload: InvestigationInput;
  draft: {id: string; runId: string; draft: ResearchDraft} | null;
  proposals: ResearchProposal[]; materials: ResearchMaterial[]; businessCallCount: number;
  approvalState: string; cancelRequested: boolean;
  canonicalApprovalDeferred?: boolean;
  events: {type: string; value: Record<string, unknown>; recordedAt: string}[];
};
export interface DiscoveryClient {
  capabilities(): Promise<DiscoveryCapabilities>;
  create(input: InvestigationInput): Promise<Job>;
  get(id: string): Promise<Investigation>;
  material(runId: string, versionId: string, offset?: number): Promise<MaterialPage>;
  cancel(id: string): Promise<Job>;
  decide(id: string, decision: "approve" | "reject", reviewHash: string): Promise<ProposalDecision>;
}
const base = "/api/v1/workbench";
async function get<T>(path: string): Promise<T> {
  const response = await fetch(base + path);
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new RequestError(response.status, payload?.error?.message || payload?.detail || `Research unavailable (${response.status})`);
  return payload;
}
export const discoveryApi: DiscoveryClient = {
  capabilities: () => get("/investigations/capabilities"),
  create: (input) => workbenchCommand("/investigations", "POST", input),
  get: (id) => get(`/investigations/${encodeURIComponent(id)}`),
  material: (id, version, offset = 0) => get(`/investigations/${encodeURIComponent(id)}/materials/${encodeURIComponent(version)}?offset=${offset}`),
  cancel: (id) => workbenchCommand(`/investigations/${encodeURIComponent(id)}/cancel`, "POST"),
  decide: (id, decision, reviewHash) => workbenchCommand(`/research-proposals/${encodeURIComponent(id)}/decision`, "POST", {decision, reviewHash}),
};
export function handoffUrl(id: string) {
  return `${base}/investigations/${encodeURIComponent(id)}/handoff`;
}

export type ReaderCitation = {eventId: string; documentId: string; versionId: string; title: string; quote: string};
export type ReaderHandoff = {id: string; status: "ready_no_model"; documentVersionId: string; citations: ReaderCitation[]};
const nonblank = (value: unknown): value is string => typeof value === "string" && !!value.trim();
function isCitation(value: unknown): value is ReaderCitation {
  return value !== null && typeof value === "object" && ["eventId", "documentId", "versionId", "title", "quote"]
    .every(key => nonblank((value as Record<string, unknown>)[key]));
}
function receipt(value: unknown): ReaderHandoff {
  const record = value as Partial<ReaderHandoff> | null;
  if (!record || !nonblank(record.id) || record.status !== "ready_no_model" || !nonblank(record.documentVersionId) ||
      !Array.isArray(record.citations) || !record.citations.every(isCitation)) throw new Error("交接记录格式无效");
  return {id: record.id, status: record.status, documentVersionId: record.documentVersionId, citations: record.citations};
}
export async function createReaderHandoff(documentVersionId: string) {
  const run = receipt(await workbenchCommand("/investigations", "POST", {documentVersionId}));
  if (run.documentVersionId !== documentVersionId) throw new Error("交接记录与当前文章版本不符");
  return run;
}
export async function getReaderHandoff(id: string) {
  const run = receipt(await get("/investigations/" + encodeURIComponent(id)));
  if (run.id !== id) throw new Error("服务返回的交接记录 ID 不符");
  return run;
}
