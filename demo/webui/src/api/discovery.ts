import { workbenchCommand, type Job } from "./workbench";
import type { ObjectRef, SourceRef } from "./research";

export type InvestigationInput = {question: string; windowDays: number; previousRunId: string | null};
export type DiscoveryCapabilities = {
  enabled: boolean; runtime: string; model: string; reasoningEffort: string;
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
  if (!response.ok) throw new Error(payload?.error?.message || payload?.detail || `Research unavailable (${response.status})`);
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
