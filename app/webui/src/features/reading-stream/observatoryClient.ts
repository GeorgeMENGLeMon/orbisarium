import { workbenchApi, workbenchCommand } from "../../api/workbench";
import type {
  LibraryCaptureStatus,
  LibraryChannelKind,
  LibraryProfile,
  LibraryVerificationStatus,
} from "./client";

export type ClaimEvidenceTag =
  | "vendor_claim"
  | "independent_user"
  | "prior_counterexample"
  | "unverified";

export type ObservatoryIssueClaim = {
  id: string;
  text: string;
  evidenceTag: ClaimEvidenceTag;
  sourceUrl: string;
  scopeNote: string;
};

export type ObservatoryIssueEvent = {
  id: string;
  title: string;
  category: string;
  eventDate: string;
  photoCapturedDate?: string | null;
  publishedDate: string;
  verifiedDate: string;
  dateDivergenceNote: string | null;
  versionScope: string;
  inheritsPriorVersionMetrics: boolean;
  summary: string;
  primaryUrl: string;
  mergedSourceUrls: string[];
  mergedSourceNotes?: string[];
  independentEvidenceCount: number;
  claims: ObservatoryIssueClaim[];
};

export type ObservatoryInvestigationEvidence = {
  id: string;
  roleLabel: string;
  evidenceTag: ClaimEvidenceTag;
  sourceTitle: string;
  sourceUrl: string;
  secondaryUrl: string | null;
  summary: string;
  limitation: string;
};

export type ObservatoryIssueBrief = {
  id: string;
  issueNumber: number;
  title: string;
  subtitle: string;
  windowStart: string;
  windowEnd: string;
  windowTimezone: string;
  verifiedDate: string;
  provenance: {
    sourcePath: string;
    sourceSha256: string | null;
    referenceSample: boolean;
    note: string;
  };
  thesis: string;
  events: ObservatoryIssueEvent[];
  deduplicationRules: string[];
  deepInvestigation: {
    id: string;
    title: string;
    question: string;
    linkedEventId: string;
    verdict: string;
    verdictBoundary: string;
    whatWouldChangeVerdict: string;
    evidenceItems: ObservatoryInvestigationEvidence[];
    proposedExperiment: {
      title: string;
      status: "not_executed" | string;
      statusLabel: string;
      executed: boolean;
      note: string;
      prCategories: string[];
    };
  };
  coverageGaps: {
    id: string;
    title: string;
    detail: string;
    url: string | null;
  }[];
};

export type ObservatoryDraftChannel = {
  id: string;
  kind: LibraryChannelKind;
  url: string;
  sourceRole: string;
  sourceRoleLabel: string;
  captureStatus: LibraryCaptureStatus;
  verificationStatus: LibraryVerificationStatus;
  note: string | null;
  selected: boolean;
};

export type ObservatoryDraft = {
  draftId: string;
  status: "pending_review";
  modelUsed: boolean;
  creationMode: string;
  input: string;
  suggestedName: string;
  suggestedKind: "person" | "organization";
  disambiguationHint: string;
  whyDraft: string;
  researchThreadDraft: string;
  identityChecks: { severity: "warning" | "info"; code: string; message: string }[];
  homonymWarning: boolean;
  existingMatches: {
    profileId: string;
    name: string;
    kind: "person" | "organization";
    disambiguation: string | null;
    checkedOn: string | null;
  }[];
  candidateChannels: ObservatoryDraftChannel[];
  readingOrderDraft: { id: string; order: number; title: string; url: string | null; why: string }[];
  openQuestionsDraft: string[];
};

export type ObservatoryDraftCommitPayload = {
  draftId?: string | null;
  name: string;
  kind: "person" | "organization";
  disambiguation?: string | null;
  why?: string | null;
  topics: string[];
  researchThread?: string | null;
  openQuestions: string[];
  readingOrder: { id?: string | null; title: string; url?: string | null; why: string }[];
  channels: {
    kind: LibraryChannelKind;
    url: string;
    sourceRole: string;
    captureStatus: LibraryCaptureStatus;
    verificationStatus: LibraryVerificationStatus;
    note?: string | null;
    selected: boolean;
  }[];
  humanReviewed: boolean;
};

export type ObservatorySearchResponse = {
  query: string;
  total: number;
  homonymWarning: boolean;
  homonymGroups: { profileIds: string[]; reason: string }[];
  matches: LibraryProfile[];
};

export type ReadingProgressResponse = {
  profileId: string;
  stepId: string;
  completed: boolean;
  profile: LibraryProfile;
};

export async function getObservatoryIssues(): Promise<{ issues: ObservatoryIssueBrief[] }> {
  return (await workbenchApi.detail(
    "workbench/reading-stream/observatory/issues",
  )) as unknown as { issues: ObservatoryIssueBrief[] };
}

export async function searchObservatory(query: string): Promise<ObservatorySearchResponse> {
  const qs = query ? `?q=${encodeURIComponent(query)}` : "";
  return (await workbenchApi.detail(
    `workbench/reading-stream/observatory/search${qs}`,
  )) as unknown as ObservatorySearchResponse;
}

export function createObservatoryDraft(input: {
  input: string;
  kind?: "auto" | "person" | "organization";
  notes?: string;
}): Promise<ObservatoryDraft> {
  return workbenchCommand("/reading-stream/observatory/drafts", "POST", input);
}

export function commitObservatoryDraft(
  payload: ObservatoryDraftCommitPayload,
): Promise<LibraryProfile> {
  return workbenchCommand("/reading-stream/observatory/drafts/commit", "POST", payload);
}

export function updateLibraryReadingProgress(
  profileId: string,
  stepId: string,
  completed: boolean,
): Promise<ReadingProgressResponse> {
  return workbenchCommand(
    `/reading-stream/library/${encodeURIComponent(profileId)}/reading-progress`,
    "POST",
    { stepId, completed },
  );
}

export type GeoItem = {
  category:string; title:string; publisher:string; body:string; url:string;
  version:string; published:string; checked:string;
};
export type GeoBoard = {
  modelReady:boolean; counts:Record<string,number>; total:number; items:GeoItem[];
  scans:{publisher:string;category:string;url:string;status:string;checked:string;total:number;added:number|null;missing:number|null}[];
  drafts:{id:string;status:string;modelUsed:boolean;model?:string;question:string;analysis:Record<string,string>;
    refs:{title:string;version:string;url:string;excerpt:string}[]}[];
  judgments:{topic_key:string;claim_text:string;created_at:string}[];
};
export async function getGeoBoard(category:string, q:string, offset:number) {
  const params = new URLSearchParams({category,q,offset:String(offset)});
  return await workbenchApi.detail("workbench/reading-stream/geo?"+params) as unknown as GeoBoard;
}
export function geoCommand(action:string, body:unknown) {
  return workbenchCommand("/reading-stream/geo/"+action,"POST",body);
}

export type DirectoryRow = {
  id: string; category: string; title: string; context: string; summary: string; state: string;
};
export type DirectoryPage = {counts: Record<string, number>; total: number; items: DirectoryRow[]};
export type GeoProfile = DirectoryRow & {
  fields: [string, string][]; sources: [string, string][]; checked: string;
  neighbors: {id:string;title:string;category:string;context:string;relation:string;evidence:string}[];
  signals: {category:string;title:string;url:string;published:string|null}[];
};
export async function getProfiles(category:string,q:string,offset:number){
  const params=new URLSearchParams({category,q,offset:String(offset)});
  return await workbenchApi.detail("workbench/reading-stream/geo/profiles?"+params) as unknown as DirectoryPage;
}
export async function getProfile(id:string){
  return await workbenchApi.detail("workbench/reading-stream/geo/profiles/"+encodeURIComponent(id)) as unknown as GeoProfile;
}
