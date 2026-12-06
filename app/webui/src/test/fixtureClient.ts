import type {
  Annotation,
  ReaderEntry,
  WorkbenchClient,
} from "../api/workbench";
import type { WorkbenchEvent } from "../data/types";
import { exampleEvents } from "../data/exampleEvents";

export function fixtureClient(
  events: readonly WorkbenchEvent[] = exampleEvents,
): WorkbenchClient {
  const items: ReaderEntry[] = events.map((event) => ({
    id: event.id,
    dataKind: "demo",
    title: event.title,
    author: null,
    sourceUrl: event.sourceUrl,
    sourceLabel: event.sourceLabel,
    sourceId: null,
    documentId: `doc_${event.id}`,
    versionId: `v_${event.id}`,
    publishedAt: null,
    capturedAt: null,
    origin: "demo",
    entities: [event.entity],
    state: { read: false, saved: false, position: 0 },
    analysis: null,
    body: event.blocks
      .map((block) => `## ${block.heading}\n\n${block.text}`)
      .join("\n\n"),
    bodyStatus: "available",
    contentHash: "fixture",
    bodyHash: "0".repeat(64),
  }));
  let selectedId: string | null = null;
  const annotations = new Map<string, Annotation[]>();
  return {
    timeline: async (params) => {
      const q = params.get("q") || "",
        view = params.get("view");
      const entities = params.getAll("entity_id");
      const filtered = items.filter(
        (i) =>
          i.title.includes(q) &&
          (!entities.length ||
            i.entities.some((entity) => entities.includes(entity.id))) &&
          (view !== "saved" || i.state.saved) &&
          (view !== "unread" || !i.state.read),
      );
      return structuredClone({
        items: filtered,
        total: filtered.length,
        nextOffset: null,
        selectedId,
        entities: items.flatMap((i) => i.entities),
      });
    },
    reader: async (id) => {
      const item = items.find((i) => i.id === id);
      if (!item) throw new Error("Not found");
      return structuredClone(item);
    },
    evidence: async (id) => {
      const item = items.find((i) => i.id === id)!;
      return {
        eventId: id,
        versionId: item.versionId,
        contentHash: item.contentHash,
        bodyStatus: item.bodyStatus,
        sourceUrl: item.sourceUrl,
        sourceLabel: item.sourceLabel,
        capturedAt: item.capturedAt,
        publishedAt: item.publishedAt,
        excerpt: item.body?.slice(0, 500) ?? null,
        status: "unavailable",
        claims: [],
      };
    },
    targetProfile: async (id) => {
      const entity = items
        .flatMap((item) => item.entities)
        .find((e) => e.id === id)!;
      return {
        identity: {
          id,
          name: entity.name,
          kind: entity.kind,
          canonicalUrl: null,
        },
        topics: [],
        whyTracked: null,
        channels: [],
        activity: items.filter((item) =>
          item.entities.some((e) => e.id === id),
        ),
        gaps: ["Official identity page has not been confirmed."],
        profileStatus: "partial",
        concepts: [],
        works: [],
        directory: null,
      };
    },
    library: async () => ({
      items: [],
      total: 0,
      nextOffset: null,
      kinds: [],
      concepts: [],
    }),
    annotations: async (id) => ({
      active: structuredClone(annotations.get(id) || []),
      stale: [],
      staleCount: 0,
    }),
    createAnnotation: async (id, input) => {
      const item = items.find((i) => i.id === id)!;
      const saved: Annotation = {
        ...input,
        id: `annotation-${Date.now()}`,
        eventId: id,
        documentId: item.documentId,
        note: input.note ?? null,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };
      annotations.set(id, [...(annotations.get(id) || []), saved]);
      return saved;
    },
    updateAnnotation: async (id, note) => {
      const annotation = [...annotations.values()]
        .flat()
        .find((a) => a.id === id)!;
      annotation.note = note;
      return structuredClone(annotation);
    },
    deleteAnnotation: async (id) => {
      for (const [eventId, rows] of annotations)
        annotations.set(
          eventId,
          rows.filter((a) => a.id !== id),
        );
    },
    state: async (id, patch) => {
      const item = items.find((i) => i.id === id)!;
      item.state = { ...item.state, ...patch };
      if (patch.selected) selectedId = id;
      return { ...item.state };
    },
    jobs: async () => ({ items: [] }),
    sources: async () => ({ items: [] }),
    detail: async () => ({}),
    importUrl: async () => {
      throw new Error("Fixture does not fetch");
    },
    refresh: async () => {
      throw new Error("Fixture does not fetch");
    },
    retry: async () => {
      throw new Error("Fixture does not fetch");
    },
  };
}
