/** Packaging only: the frozen read model and existing document DTOs are unchanged.
 * All indexes are dataset-local. Provenance blobs are not UI relationship refs.
 */
import type { FixtureBundle, SourceRef } from "../../../../contracts/ui-read-model-v0.1";
import type { Document, DocumentVersion } from "../../contract";

export type ViewKind = "entitySnapshots" | "searchResponses" | "localNeighborhoods"
  | "researchQuestions" | "researchThreads" | "signals";
export interface DatasetExport {
  label: "GROUNDED" | "SYNTHETIC";
  models: FixtureBundle;
  documents: Record<string, Document>;
  documentVersions: Record<string, DocumentVersion>;
  representations: Record<string, SourceRef>;
  repositoryDocuments: Record<string, SourceRef>;
  bodyAvailability: "audited_excerpts_only_full_bodies_intentionally_omitted";
  views: Record<ViewKind, string[]>;
}
export interface UIExport {
  exportVersion: "ui-fixture-export.v0.1";
  contractVersion: "ui-read.v0.1";
  preparedOn: string;
  projectionAsOf: string;
  inputs: { path: string; sha256: string }[];
  datasets: { grounded: DatasetExport; synthetic: DatasetExport };
  cases: { id: string; dataset: "grounded" | "synthetic"; view: ViewKind; idRef: string }[];
  limitations: string[];
}
