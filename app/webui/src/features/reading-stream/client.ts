import { RequestError, workbenchApi, workbenchCommand } from "../../api/workbench";

export type StreamCitation = { itemId: string; versionId: string; quote: string; sectionId: string; label: string };
export type FocusedDiagramNode = {
  tag: "figure"|"div"|"span"|"ol"|"li"|"dl"|"dt"|"dd"|"p";
  classes: string[]; children: (FocusedDiagramNode | string)[];
};
export type FocusedImage = { sourceUrl: string; alt: string; assetId: string | null; variantUrl?: string };
export type FocusedBlock = { start: number; end: number } & (
  | { kind: "images"; images: FocusedImage[]; cover?: boolean; captionLine?: number }
  | { kind: "diagram"; label: string; tree: FocusedDiagramNode }
  | { kind: "textFigure"; captionLine: number }
);
export type StreamItem = {
  id: string; versionId: string; kind: "original" | "paper" | "report" | "idea";
  publisher: string; title: string; url: string | null; publishedAt: string | null;
  author: string | null; avatarUrl: string | null; versionLabel?: string;
  sourceOrganizationId?: string;
  publisherPresentation?: {heroUrl?:string; heroAlt?:string; snapshotUrl?:string};
  focusedMedia?: { versionId: string; sections: Record<string, FocusedBlock[]> };
  sections: {id:string; heading:string; body:string}[]; citations: StreamCitation[];
};
export type StreamState = {
  revealedIds: string[]; savedIds: string[]; readIds: string[]; hand: "left" | "right";
  bookmarks: {itemId:string; versionId:string; sectionId:string}[];
  notes: {itemId:string; versionId:string; text:string}[];
};
export type StreamData = {
  assistedSearchAvailable?: boolean;
  assistedSearchProvider?: "openai" | "ollama" | null;
  items: StreamItem[]; state: StreamState;
  graph: {nodes:{id:string; label:string; kind:string; entityType?:"organization"; url?:string; avatarUrl?:string|null}[]; edges:{source:string; target:string; kind:string; label:string; citation:StreamCitation | null}[]};
};
export type StreamAction = {
  type: "reveal"|"read"|"save"|"bookmark"|"hand"|"note"; itemId?:string; versionId?:string; sectionId?:string; value?:boolean|string;
};
export async function getStream():Promise<StreamData> {
  return await workbenchApi.detail("workbench/reading-stream") as unknown as StreamData;
}
export function act(action:StreamAction):Promise<{state:StreamState}> {
  return workbenchCommand("/reading-stream/actions", "POST", action);
}

export type LibraryChannelKind = "website" | "blog" | "x" | "scholar" | "github" | "rss" | "other";
export type LibraryChannel = { id: string; kind: LibraryChannelKind; url: string; evidenceUrl: string | null };
export type LibraryActivity = { title: string; url: string; publishedAt: string; channelId: string; sourceUrl: string; discoveredAt?: string };
export type LibraryProfile = {
  id: string; name: string; kind: "person" | "organization";
  channels: LibraryChannel[]; activity: LibraryActivity[]; origin: "observatory" | "manual"; checkedOn: string | null;
  refreshFeedUrl?: string;
};
export type LibraryRefresh = { status: "updated" | "unchanged"; checkedAt: string; newUrls: string[]; profile: LibraryProfile };
export type LibraryCatalog = { profiles: LibraryProfile[]; candidates: LibraryProfile[]; replay?: boolean };
const libraryPath = "/reading-stream/library";
export async function getLibrary(): Promise<LibraryCatalog> {
  return await workbenchApi.detail("workbench" + libraryPath) as unknown as LibraryCatalog;
}
export function addLibraryProfile(input: {candidateId: string} | Pick<LibraryProfile,"name"|"kind">): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath, "POST", input);
}
export function addLibraryChannel(profileId: string, input: Pick<LibraryChannel,"kind"|"url">): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath + "/" + encodeURIComponent(profileId) + "/channels", "POST", input);
}
export function removeLibraryChannel(profileId: string, channelId: string): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath + "/" + encodeURIComponent(profileId) + "/channels/" + encodeURIComponent(channelId), "DELETE");
}
export function refreshLibraryProfile(profileId: string): Promise<LibraryRefresh> {
  return workbenchCommand(libraryPath + "/" + encodeURIComponent(profileId) + "/refresh", "POST", undefined, undefined, false);
}
export function resetLibraryReplay(): Promise<LibraryProfile> {
  return workbenchCommand(libraryPath + "/replay/reset", "POST");
}

export type ReadingStreamPageRef = { itemId: string; versionId: string };
export type ReadingStreamContextPage = ReadingStreamPageRef & Pick<StreamItem, "title" | "kind" | "publisher" | "url">;
export type ReadingStreamContextRequest = { active: ReadingStreamPageRef; open: ReadingStreamPageRef[]; includeOpen: boolean };
export type ReadingStreamContext = { active: ReadingStreamContextPage; open: ReadingStreamContextPage[]; includeOpen: boolean };

export async function requestReadingStreamContext(input: ReadingStreamContextRequest): Promise<ReadingStreamContext> {
  if (input.includeOpen !== true && input.open.length) {
    throw new RequestError(422, "Open pages require explicit consent");
  }
  // Structural typing permits richer objects; only identities belong on the wire.
  const ref = ({ itemId, versionId }: ReadingStreamPageRef) => ({ itemId, versionId });
  return workbenchCommand("/reading-stream/context", "POST", {
    active: ref(input.active), open: input.open.map(ref), includeOpen: input.includeOpen,
  });
}
