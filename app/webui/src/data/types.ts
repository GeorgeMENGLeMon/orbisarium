export type ReaderBlock = {
  id: string;
  heading: string;
  text: string;
};

// Frontend teaching data only; this is not the backend API contract.
export type WorkbenchEvent = {
  id: string;
  dataKind: 'demo';
  title: string;
  entity: { id: string; name: string; kind: 'person' | 'lab' };
  sourceLabel: string;
  sourceUrl: string | null;
  publishedAt: string | null;
  blocks: readonly ReaderBlock[];
};
