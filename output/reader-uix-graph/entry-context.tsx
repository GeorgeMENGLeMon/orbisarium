import { createContext, useContext, type ReactNode } from "react";
import { Network } from "lucide-react";
import type { EntitySnapshot, ObjectRef, ResearchClient } from "../../webui/src/api/research";

export type GraphEntry = {
  center: ObjectRef;
  label: string;
  client: ResearchClient;
  scope: "reviewed" | "local" | "stress";
  onDocument?: (id: string) => boolean;
};
const OpenGraph = createContext<(entry: GraphEntry) => void>(() => {});
export function GraphEntries({ open, children }: { open: (entry: GraphEntry) => void; children: ReactNode }) {
  return <OpenGraph.Provider value={open}>{children}</OpenGraph.Provider>;
}
export function GraphButton({ entry, label = "Relations" }: { entry: GraphEntry; label?: string }) {
  const open = useContext(OpenGraph);
  return <button type="button" className="kg-button kg-entry" aria-haspopup="dialog" onClick={() => open(entry)}><Network size={16} aria-hidden="true" />{label}</button>;
}
export function EntityGraphEntry({ snapshot, client }: { snapshot: EntitySnapshot; client: ResearchClient }) {
  return <GraphButton entry={{ center: snapshot.ref, label: snapshot.displayName, client, scope: "reviewed" }} />;
}
export function versionedUrl(url: string, label: string) {
  const match = /^arXiv:(\d{4}\.\d+v\d+)$/.exec(label);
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
