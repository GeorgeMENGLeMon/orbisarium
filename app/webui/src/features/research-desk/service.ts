import { workbenchCommand, type ReaderEntry } from "../../api/workbench";
import type { Citation, NoteDraft, ResearchNote } from "./noteModel";

const base = "/api/v1/workbench/workpad";
async function read<T>(path: string): Promise<T> {
  const response = await fetch(base + path, {cache: "no-store", credentials: "same-origin"});
  if (!response.ok) throw new Error(`Workpad · ${response.status}`);
  return response.json();
}
export async function notesEnabled() {
  const caps = await read<Record<string, unknown>>("/capabilities");
  return caps.enabled === true && caps.modelCalls === false && caps.collection === false && caps.canonicalWrites === false;
}
export const listNotes = () => read<{items: ResearchNote[]; total: number}>("/notes");
export const getNote = (id: string) => read<ResearchNote>("/notes/" + encodeURIComponent(id));
export type ExactSource = ReaderEntry & {representationId: string; representationHash: string};
export async function getVersion(event: string, version: string, ref?: Pick<Citation,"representationId"|"representationHash"> & Partial<Pick<Citation,"contentHash">>) {
  if (ref && (!ref.representationHash || !ref.representationId)) throw new Error("No exact representation recorded");
  const query = ref ? "?" + new URLSearchParams({representation_id: ref.representationId!, representation_hash: ref.representationHash!}) : "";
  const source = await read<ExactSource>(`/sources/${encodeURIComponent(event)}/versions/${encodeURIComponent(version)}${query}`);
  if (source.id !== event || source.versionId !== version || source.bodyStatus !== "available" ||
      (ref && ((ref.contentHash !== undefined && source.contentHash !== ref.contentHash) || source.representationHash !== ref.representationHash ||
       source.representationId !== ref.representationId))) throw new Error("Exact source version unavailable");
  return source;
}
export function saveNote(draft: NoteDraft, commandId: string) {
  return workbenchCommand<ResearchNote>("/workpad/notes", "POST", {...draft, commandId, sources:
    draft.sources.map(({eventId, versionId, contentHash, representationId, representationHash}) =>
      ({eventId, versionId, contentHash, representationId, representationHash}))});
}
