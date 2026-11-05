export type CollectionArticle = {
  eventId: string | null;
  title: string;
  url: string;
  sourceId: string;
  sourceIds?: string[];
  read?: boolean;
  saved?: boolean;
  pdfUrl?: string | null;
  htmlUrl?: string | null;
  detailError?: string | null;
  author: string | null;
  publishedAt: string | null;
  updatedAt: string | null;
  capturedAt: string | null;
  quality: string;
  reason: string | null;
  importantReason: string | null;
  excerpt: string | null;
};
export type CollectionSnapshot = {
  selectedId?: string | null;
  presets: {
    id: string;
    name: string;
    url: string;
    enabled: boolean;
    lastChecked: string | null;
    lastSuccess: string | null;
    status: string;
    error: string | null;
    counts: Record<string, number>;
  }[];
  job: { id: string; status: string; processed: number; total: number; error: string | null } | null;
  articles: CollectionArticle[];
};
export interface CollectionClient {
  get(): Promise<CollectionSnapshot | null>;
  refresh(): Promise<unknown>;
  cancel(): Promise<unknown>;
  toggle(id: string, enabled: boolean): Promise<unknown>;
}
