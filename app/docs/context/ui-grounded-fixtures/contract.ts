/** Offline design-validation DTO. Not a replacement for production API types.
 * Source-bearing values are local snapshots, not independently verified truth.
 */
export type Id = string;
export type SourceRef = { record: string; path: string; transform?: string };
export type FieldSources = Record<string, SourceRef[]>;
export type EntityKind =
  | "person" | "lab" | "organization" | "team" | "research_group"
  | "department" | "seminar" | "institute" | "project" | "community";

export interface Entity {
  id: Id;
  name: string;
  kind: EntityKind;
  canonicalUrl: string | null;
  whyTracked: string | null; // Editorial rationale, not the person's biography.
  channels: { type: string; url: string; status: "unverified"; lastSuccess: null }[];
  conceptIds: Id[];
  recommendedWorkIds: Id[];
  directory: {
    reviewStatus: string; checkedOn: string | null; autoCapture: "unverified";
    missingChannels: string[]; questions: string[]; classificationNotes: string[];
  };
  portrait: null;
  currentRole: null;
  currentOrganization: null;
  careerTimeline: never[];
  education: never[];
  eventIds: Id[]; // Only events present in this fixture, not a full timeline.
  activityCount: number; // All local linked events at snapshot time.
  missing: string[];
  provenance: FieldSources;
}
export type Person = Entity & { kind: "person" };
// Preserve team/group/department/seminar types; do not recast all as labs.
export type Lab = Entity & { kind: "lab" };
export interface Work {
  id: Id; name: string; url: string; workType: string;
  relation: "recommended_reading";
  targetIds: Id[];
  authors: null; publishedAt: null;
  reviews: { text: string; recordId: string; checkedOn: string | null }[];
  provenance: SourceRef[];
}
export interface Concept {
  id: Id; name: string; basis: "directory_topic";
  targetIds: Id[]; totalTargetCount: number; provenance: SourceRef[];
}
export interface Event {
  id: Id; title: string; author: string | null; url: string;
  sourceId: Id | null; sourceLabel: string | null;
  documentId: Id; versionId: Id;
  publishedAt: string | null; capturedAt: string; origin: string;
  entities: { id: Id; name: string; kind: string; role?: string }[];
  timeBasis: "published" | "captured";
  analysis: null; evidenceStatus: "unavailable";
  auditWarnings: string[]; provenance: FieldSources;
}
export interface Source {
  id: Id; name: string; kind: string | null;
  health: { source_id: Id; status: string; last_success: string | null; last_attempt: string | null } | null;
  provenance: SourceRef[];
}
export interface Document {
  id: Id; canonicalUrl: string; privacyScope: string; rightsBasis: string;
  provenance: SourceRef[];
}
export interface DocumentVersion {
  id: Id; documentId: Id; versionNumber: number;
  contentHash: string; bodyHash: string; representationId: Id;
  bodyCharacters: number; bodyStatus: "available_locally";
  excerpt: string;
  excerptRange: { start: number; end: number; unit: "unicode_code_points" };
  body: null; omissionReason: "rights_private_review_required";
  provenance: SourceRef[];
  bodyLocator: { representationId: Id; sha256: string };
}
export interface Relationship {
  id: Id; fromId: Id; toId: Id;
  kind: "similarity"; // No factual or hypothesis edges in this dataset.
  basis: "directory_topic" | "recommended_reading";
  label: string; provenance: SourceRef[];
}
export interface Activity {
  id: Id; kind: string; status: string; created_at: string; updated_at: string;
  meaning: "local_acquisition_job_not_research_news"; provenance: SourceRef[];
}
// Future populated fixtures must use real anchors, not arbitrary success badges.
export interface Evidence {
  id: Id; eventId: Id; documentId: Id; versionId: Id; contentHash: string;
  claimText: string; quoteText: string; sourceUrl: string;
  verification: "source_bound"; provenance: SourceRef[];
}
export interface Annotation {
  id: Id; eventId: Id; documentId: Id; versionId: Id; bodyHash: string;
  blockId: string; startOffset: number; endOffset: number; quoteText: string;
  note: string | null; createdAt: string; updatedAt: string;
  offsetUnit: "utf16_code_units_in_semantic_block"; provenance: SourceRef[];
}
export interface GraphCase {
  id: string; rootId: Id; nodeIds: Id[]; relationshipIds: Id[];
  maxHops: number; basis: "catalogue_associations_only"; truncated: boolean;
}
export interface FixtureBundle {
  schemaVersion: "ui-grounding.v1";
  observedOn: string; timezone: "Asia/Shanghai";
  dataClass: "local_record_snapshot_not_live_truth"; repositoryRevision: string;
  entities: Record<Id, Entity>; concepts: Record<Id, Concept>; works: Record<Id, Work>;
  events: Record<Id, Event>; sources: Record<Id, Source>;
  documents: Record<Id, Document>; documentVersions: Record<Id, DocumentVersion>;
  relationships: Record<Id, Relationship>; activities: Record<Id, Activity>;
  evidence: Evidence[]; annotations: Annotation[];
  scenarios: {
    people: { id: string; entityId: Id; meaning: string }[];
    graphs: GraphCase[];
    readers: ({ id: string; eventId: Id; characters?: number; reason?: string } | { id: string; status: "unavailable"; reason: string })[];
    sameNamePair: { status: "unavailable"; reason: string };
    timeline: {
      order: string; archiveEventIds: Id[]; datesShifted: false;
      currentWindow: { startDay: string; endDay: string; eventIds: Id[] };
      userReadState: "not_exported";
    };
  };
  provenanceRecords: Record<string, {
    table: string; recordId: Id; fields: Record<string, unknown>; sha256: string;
  }>;
}
export interface LocalReaderBundle {
  schemaVersion: "ui-grounding.reader-local.v1";
  distribution: "local_only_do_not_upload_without_rights_review";
  documents: Record<Id, {
    eventId: Id; versionId: Id; representationId: Id;
    bodyHash: string; body: string; format: "untrusted_markdown";
  }>;
}
