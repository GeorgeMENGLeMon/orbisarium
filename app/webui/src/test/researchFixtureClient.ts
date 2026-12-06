// Test-only transport; the application never imports the portable packet.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { FixtureBundle } from "../../../docs/contracts/ui-read-model-v0.1";
import type {
  DocumentVersion,
  ResearchClient,
  SourceRef,
  SearchResponse,
} from "../api/research";
import { vi } from "vitest";

const packet = JSON.parse(
  readFileSync(
    resolve(
      process.cwd(),
      "../docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json",
    ),
    "utf8",
  ),
);
export function researchFixtureClient(
  dataset: ResearchClient["dataset"] = "grounded",
): ResearchClient {
  const data = packet.datasets[dataset];
  const models = data.models as FixtureBundle;
  const requireValue = <T>(value: T | undefined): T => {
    if (value === undefined) throw new Error("Fixture object not found");
    return structuredClone(value);
  };
  return {
    dataset,
    search: vi.fn(async (query): Promise<SearchResponse> => {
      const found = models.searches.find((s) => s.query === query);
      const group = () => ({
        items: [],
        total: 0,
        cursor: null,
        truncated: false,
        issues: [],
      });
      return found
        ? structuredClone(found)
        : {
            contractVersion: "ui-read.v0.1",
            id: "empty",
            query,
            intent: "library",
            scope: "Test fixture",
            asOf: null,
            groups: {
              matches: group(),
              related: group(),
              mentioned_in: group(),
            },
            issues: [],
          };
    }),
    snapshot: vi.fn(async (id) => requireValue(models.entities[id])),
    neighborhood: vi.fn(async (id, history) => {
      const value = requireValue(
        models.neighborhoods.find(
          (n) =>
            n.center.id === id && n.query.includeHistory === Boolean(history),
        ),
      );
      if (!history) {
        value.nodes = value.nodes.filter(
          (node) => !node.memberships.includes("history"),
        );
        value.query.includeHistory = false;
      }
      return value;
    }),
    relation: vi.fn(async (id) => requireValue(models.relations[id])),
    assertion: vi.fn(async (id, revision) =>
      requireValue(models.assertions[`${id}@${revision}`]),
    ),
    evidence: vi.fn(async (id) => requireValue(models.evidence[id])),
    signals: vi.fn(async (id) =>
      Object.values(models.signals).filter((s) =>
        s.involvedObjects.some((o) => o.object.id === id),
      ),
    ),
    signal: vi.fn(async (id) => requireValue(models.signals[id])),
    document: vi.fn(
      async (id) => requireValue(data.documentVersions[id]) as DocumentVersion,
    ),
    repository: vi.fn(
      async (id) => requireValue(data.repositoryDocuments[id]) as SourceRef,
    ),
    source: vi.fn(async (ref) => {
      const record = requireValue(models.provenanceRecords[ref.record]);
      let value: unknown = record.fields;
      for (const part of ref.path.slice(1).split("/"))
        value = (value as Record<string, unknown>)[
          part.replaceAll("~1", "/").replaceAll("~0", "~")
        ];
      return { ref, value };
    }),
  };
}
