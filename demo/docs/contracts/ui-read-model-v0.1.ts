/** Review-ready read contract, not a deployed API or database schema. */
export type Id = string;
export type ObjectKind =
  | "person" | "lab" | "organization" | "team" | "research_group"
  | "department" | "seminar" | "institute" | "project" | "community"
  | "work" | "concept" | "document" | "signal" | "question" | "thread";
export interface ObjectRef { id: Id; kind: ObjectKind }
export interface RevisionRef { id: Id; revision: number }
export interface SourceRef { record: string; path: string; transform?: string }
export type FieldSources = Record<string, SourceRef[]>;
export type Origin =
  | "repository_snapshot" | "repository_derived" | "external_primary_source"
  | "synthetic_contract_case";
export interface Traceable { origin: Origin; provenance: FieldSources }
export interface DateValue {
  value: string; precision: "timestamp" | "day" | "month" | "year";
}
export type KnownDate = DateValue | null; // Null is unknown, not midnight.
export type Freshness = "unknown" | "historical" | "recent_observation";
export type AssertionRevisionAction = "assertion" | "correction" | "retraction" | "supersession";
export interface Gap { code: string; detail: string }
export type VerificationState = "candidate" | "supported" | "disputed" | "unresolved" | "refuted";
export type EpistemicCategory = "factual" | "semantic" | "research_hypothesis";
export interface Verification {
  state: VerificationState;
  basis: "source_bound" | "catalogue_assignment" | "not_reviewed" | "fictional_case";
  rationale: string; assessedOn: KnownDate;
  independentCorroboration: "not_assessed" | "none" | "present";
}
export interface AssertionView extends Traceable {
  id: Id; revision: number;
  subject: ObjectRef; predicate: string;
  object: { kind: "reference"; ref: ObjectRef } | { kind: "value"; value: string | number | boolean };
  qualifiers: Record<string, string | number | boolean>;
  epistemicCategory: EpistemicCategory;
  validFrom: KnownDate; validTo: KnownDate;
  intervalConvention: "half_open" | "source_unspecified" | "not_applicable";
  publishedAt: KnownDate; observedAt: KnownDate; recordedAt: KnownDate;
  evidenceIds: Id[]; verification: Verification;
  supersedes: RevisionRef | null;
  revisionAction: AssertionRevisionAction; revisionReason: string | null;
  asOf: DateValue; freshness: Freshness;
}
export type TemporalFactView = AssertionView & { epistemicCategory: "factual" };
export interface EntityRelationView extends Traceable {
  id: Id; assertion: RevisionRef;
  from: ObjectRef; to: ObjectRef;
  meaning: string; label: string;
  epistemicCategory: EpistemicCategory; verification: Verification;
  explanation: string; evidenceIds: Id[];
}
export interface EntitySnapshot extends Traceable {
  ref: ObjectRef; displayName: string; aliases: string[]; canonicalUrl: string | null;
  identityState: "candidate" | "resolved" | "unresolved";
  asOf: DateValue; freshness: Freshness;
  tracking: "unknown" | "not_tracked" | "active" | "paused";
  portrait: { url: string; sourceUrl: string; usageBasis: string } | null;
  workMetadata: {
    workType: string; authorNames: string[] | null;
    publishedAt: KnownDate; publicationDateBasis: string | null;
  } | null;
  currentFactRefs: RevisionRef[]; historyAvailable: boolean;
  researchDirectionRefs: ObjectRef[]; recommendedWorkRefs: ObjectRef[];
  sourceChannels: { type: string; url: string; captureStatus: "unverified" | "success" | "failed"; lastSuccess: KnownDate }[];
  directory: {
    rationale: string | null; checkedOn: KnownDate; reviewStatus: string;
    missingChannels: string[]; questions: string[];
  } | null;
  gaps: Gap[];
}
export interface TrackedEntity extends Traceable {
  id: Id; target: ObjectRef; state: "active" | "paused" | "retired";
  reason: string; allowedChannelUrls: string[];
  threadIds: Id[]; questionIds: Id[];
  budget: { maxAttempts: number; period: string } | null;
}
export interface EvidenceReference extends Traceable {
  id: Id;
  source: {
    kind: "document_version"; documentId: Id; versionId: Id; contentHash: string;
    anchorId: Id | null;
  } | {
    kind: "external_source"; url: string; checkedOn: DateValue;
    versionLabel: string | null; locator: string;
  } | {
    kind: "repository"; path: string; sha256: string; startLine: number; endLine: number;
  } | { kind: "synthetic"; caseId: string };
  quote: string | null; scope: string;
  uses: {
    target: RevisionRef & { kind: "assertion" | "answer" | "hypothesis" };
    polarity: "supports" | "contradicts" | "qualifies"; scope: string;
  }[];
  limitations: string[];
}
export interface SignalView extends Traceable {
  id: Id; title: string; signalType: string;
  state: "candidate" | "source_bound" | "supported" | "disputed" | "rejected";
  involvedObjects: { object: ObjectRef; role: string }[];
  occurredAt: KnownDate; publishedAt: KnownDate; observedAt: KnownDate; recordedAt: KnownDate;
  timeBasis: "occurred" | "published" | "observed" | "unknown";
  sourceUrl: string | null; documentId: Id | null; documentVersionId: Id | null;
  threadIds: Id[]; questionIds: Id[]; evidenceIds: Id[];
  interpretationState: "unavailable" | "draft" | "version_bound";
  gaps: Gap[];
}
export interface QuestionRevision extends Traceable {
  questionId: Id; revision: number; text: string;
  scope: { objectRefs: ObjectRef[]; target: string; answerCriteria: string };
  recordedAt: KnownDate; supersedesRevision: number | null; changeReason: string;
}
export interface CandidateAnswerView extends Traceable {
  id: Id; revision: number; question: RevisionRef;
  text: string; assertionRefs: RevisionRef[];
  evidenceIds: Id[]; state: VerificationState; limitations: string[];
}
export interface ResearchQuestionView extends Traceable {
  id: Id; currentRevision: number; revisionIds: string[];
  status: "open" | "investigating" | "answered_with_gaps" | "resolved" | "blocked" | "superseded";
  linkedObjects: ObjectRef[]; threadIds: Id[];
  relevantEvidence: { evidenceId: Id; purpose: "relevant_background" | "motivated_question" }[];
  candidateAnswerRefs: RevisionRef[];
  reframes: { questionId: Id; reason: string }[];
  childQuestionIds: Id[]; nextInvestigationStep: string | null;
  gaps: Gap[];
}
export interface ResearchThreadView extends Traceable {
  id: Id; title: string; dossierId: Id | null; scope: string;
  status: "open" | "investigating" | "blocked" | "paused" | "closed";
  objectLinks: { object: ObjectRef; role: string; reason: string }[];
  questionIds: Id[]; signalIds: Id[];
  progress: { id: Id; label: string; recordedAt: KnownDate; refs: ObjectRef[] }[];
  nextInvestigationStep: string | null; gaps: Gap[];
}
export type SearchGroup = "matches" | "related" | "mentioned_in";
export interface NavigationAction {
  type: "recenter" | "open_object" | "open_signal" | "open_question" | "open_thread"
    | "open_document" | "open_source" | "open_repository";
  target: ObjectRef; href: string | null;
}
export interface SearchResult extends Traceable {
  id: Id; group: SearchGroup; object: ObjectRef; label: string;
  matchReason: string; matchedField: string;
  matchKind: "exact" | "alias" | "prefix" | "partial" | "structured" | "curated" | "semantic" | "mention";
  rankTier: number; sourceRefs: SourceRef[];
  snippet: { text: string; sourceRefs: SourceRef[] } | null;
  action: NavigationAction;
}
export interface SearchResponse {
  contractVersion: "ui-read.v0.1"; id: string; query: string;
  intent: "graph_find" | "library" | "global"; scope: string; asOf: KnownDate;
  groups: Record<SearchGroup, {
    items: SearchResult[]; total: number; cursor: string | null;
    truncated: boolean; issues: Gap[];
  }>;
  issues: Gap[];
}
export type ViewGroup = "core" | "network" | "context" | "history";
export interface LocalNeighborhood {
  contractVersion: "ui-read.v0.1"; id: string; center: ObjectRef;
  query: {
    maxHops: number; nodeLimit: number;
    includeIdentityCandidates: boolean; includeHistory: boolean;
    includeHypotheses: boolean; includeMentions: false;
  };
  nodes: {
    object: ObjectRef; primaryGroup: ViewGroup;
    memberships: ViewGroup[]; hopCount: number; inclusionReason: string;
    relationContext: {
      relationId: Id; assertion: RevisionRef;
      epistemicCategory?: EpistemicCategory;
      evidenceIds: Id[]; verification: Verification;
      temporalStatus: "current" | "historical" | "atemporal" | "unknown";
    }[];
  }[];
  relationIds: Id[];
  excluded: { reason: string; count: number | null }[];
  truncated: boolean; cursor: string | null; issues: Gap[];
}
export interface MonitoringCase extends Traceable {
  id: Id; target: ObjectRef;
  capture: { id: Id; state: "success" | "failed"; detail: string };
  observations: { id: Id; versionLabel: string; observedAt: KnownDate }[];
  candidateChange: {
    id: Id; meaning: string; state: "unresolved" | "supported" | "rejected";
    beforeObservationId: Id; afterObservationId: Id; reason: string;
  } | null;
  verifiedSignalId: Id | null; revisedFactRef: RevisionRef | null;
}
export interface FixtureBundle {
  contractVersion: "ui-read.v0.1"; preparedOn: string;
  datasetClass: "grounded" | "synthetic"; basisObservedOn: string | null;
  entities: Record<Id, EntitySnapshot>;
  trackedEntities: Record<Id, TrackedEntity>;
  assertions: Record<string, AssertionView>;
  temporalFacts: Record<string, TemporalFactView>;
  relations: Record<Id, EntityRelationView>;
  signals: Record<Id, SignalView>;
  evidence: Record<Id, EvidenceReference>;
  questionRevisions: Record<string, QuestionRevision>;
  answers: Record<string, CandidateAnswerView>;
  questions: Record<Id, ResearchQuestionView>;
  threads: Record<Id, ResearchThreadView>;
  searches: SearchResponse[];
  neighborhoods: LocalNeighborhood[];
  monitoringCases: MonitoringCase[];
  provenanceRecords: Record<string, {
    table: string; recordId: Id; fields: Record<string, unknown>; sha256: string;
  }>;
  scenarios: { id: string; refs: ObjectRef[]; purpose: string; limitation: string | null }[];
}
