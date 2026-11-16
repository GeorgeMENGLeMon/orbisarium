import { createContext, useContext, type ReactNode } from "react";
import { ArrowLeft, Network } from "lucide-react";
import type { EntitySnapshot, LocalNeighborhood, ObjectRef, ResearchClient } from "../../api/research";
import "./styles.css";

export type GraphScope = "reviewed" | "local";
export type GraphResearchClient = ResearchClient & {
  neighborhoodCandidates?: (id: string, signal?: AbortSignal) => Promise<LocalNeighborhood>;
};
export type GraphEntry = {
  center: ObjectRef;
  label: string;
  client: GraphResearchClient;
  scope: GraphScope;
  onDocument?: (id: string) => boolean | Promise<boolean>;
};
const OpenGraph = createContext<{ open: (entry: GraphEntry) => void; scope: GraphScope; resume?: () => void } | null>(null);

export function GraphEntries({ open, scope = "reviewed", resume, children }: {
  open: ((entry: GraphEntry) => void) | null; scope?: GraphScope; resume?: () => void; children: ReactNode;
}) {
  return <OpenGraph.Provider value={open ? { open, scope, resume } : null}>{children}</OpenGraph.Provider>;
}

export function GraphReturn() {
  const resume = useContext(OpenGraph)?.resume;
  if (!resume) return null;
  return <button type="button" className="kg-button kg-return" onClick={resume}>
    <ArrowLeft size={16} aria-hidden="true" />Back to graph
  </button>;
}

export function GraphButton({ entry, label = "Relations" }: { entry: GraphEntry; label?: string }) {
  const context = useContext(OpenGraph);
  if (!context) return null;
  return <button type="button" className="kg-button kg-entry" title={label} aria-haspopup="dialog" onClick={() => context.open(entry)}>
    <Network size={16} aria-hidden="true" />{label}
  </button>;
}

export function EntityGraphEntry({ snapshot, client }: { snapshot: EntitySnapshot; client: GraphResearchClient }) {
  const context = useContext(OpenGraph);
  if (!context) return null;
  return <GraphButton entry={{ center: snapshot.ref, label: snapshot.displayName, client, scope: context.scope }} />;
}

export function versionedUrl(url: string, label: string | null | undefined) {
  const match = /^arXiv:(\d{4}\.\d+v\d+)$/.exec(label ?? "");
  if (match && url === "https://arxiv.org/abs/" + match[1].replace(/v\d+$/, "")) return "https://arxiv.org/abs/" + match[1];
  return url;
}

export function paperSource(snapshot: EntitySnapshot) {
  if (snapshot.ref.kind !== "work" || snapshot.workMetadata?.workType !== "paper") return null;
  const url = snapshot.canonicalUrl;
  if (!url?.startsWith("https://")) return null;
  const version = (snapshot.provenance["/canonicalUrl"] ?? []).map(p =>
    /^external_primary:(arxiv:\d{4}\.\d+v\d+)$/.exec(p.record)?.[1]).find(Boolean);
  if (!version) return { url, version: null };
  const label = version.replace("arxiv:", "arXiv:");
  const pinned = versionedUrl(url, label);
  return { url: pinned, version: pinned === "https://arxiv.org/abs/" + version.slice(6) ? label : null };
}
