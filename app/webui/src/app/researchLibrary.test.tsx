import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { test, expect, vi } from "vitest";
import {
  ResearchLibraryWorkspace,
  knownDate,
} from "../features/library/ResearchLibraryWorkspace";
import { researchFixtureClient } from "../test/researchFixtureClient";
import {
  createResearchClient,
  safeExternalUrl,
  type SearchResponse,
} from "../api/research";

test("ReAct separates matches, related and repository mentions, with safe source navigation", async () => {
  const user = userEvent.setup();
  const client = researchFixtureClient();
  render(
    <ResearchLibraryWorkspace client={client} active onDirectory={vi.fn()} />,
  );
  await user.type(
    screen.getByRole("textbox", { name: "Search research Library" }),
    "ReAct",
  );
  const matches = await screen.findByRole("region", { name: "Matches" });
  expect(within(matches).getByRole("button", { name: "ReAct" })).toBeVisible();
  expect(within(matches).getAllByText("Matched: displayName")).toHaveLength(2);
  expect(
    within(screen.getByRole("region", { name: "Related" })).getByText(
      /not proof of author identity/,
    ),
  ).toBeVisible();
  const mentions = screen.getByRole("region", { name: "Mentioned in" });
  await user.click(
    within(mentions).getByRole("button", {
      name: "docs/research/topics/research-agents.md",
    }),
  );
  expect(await screen.findByText(/Audited excerpt only/)).toBeVisible();
  expect(
    await within(screen.getByLabelText("Research source reader")).findByText(
      /ReAct 研究将推理与行动/,
    ),
  ).toBeVisible();
  expect(client.repository).toHaveBeenCalledWith(
    "fixture_document_react_guide",
    expect.anything(),
  );
  expect(client.source).toHaveBeenCalled();
});

test("a synthetic profile keeps temporal facts, source status and historical objects distinct", async () => {
  const user = userEvent.setup();
  const client = researchFixtureClient("synthetic");
  const snapshot = await client.snapshot("fixture_person_a");
  client.search = vi.fn(
    async (): Promise<SearchResponse> => ({
      contractVersion: "ui-read.v0.1",
      id: "fictional-search",
      query: "Example",
      intent: "library",
      scope: "SYNTHETIC ONLY",
      asOf: snapshot.asOf,
      groups: {
        matches: {
          items: [
            {
              id: "case-a",
              group: "matches",
              object: snapshot.ref,
              label: snapshot.displayName,
              matchReason: "Fictional identity case",
              matchedField: "displayName",
              matchKind: "exact",
              rankTier: 1,
              sourceRefs: [],
              snippet: null,
              action: { type: "open_object", target: snapshot.ref, href: null },
              origin: "synthetic_contract_case",
              provenance: {},
            },
          ],
          total: 1,
          cursor: null,
          truncated: false,
          issues: [],
        },
        related: {
          items: [],
          total: 0,
          cursor: null,
          truncated: false,
          issues: [],
        },
        mentioned_in: {
          items: [],
          total: 0,
          cursor: null,
          truncated: false,
          issues: [],
        },
      },
      issues: [],
    }),
  );
  render(
    <ResearchLibraryWorkspace client={client} active onDirectory={vi.fn()} />,
  );
  expect(screen.getByText(/SYNTHETIC · Fictional/)).toBeVisible();
  await user.type(screen.getByRole("textbox"), "Example");
  await user.click(
    await screen.findByRole("button", { name: "Example Researcher A" }),
  );
  const profile = screen.getByLabelText("Entity profile");
  expect(
    (await within(profile).findAllByText(/unknown end is not proof/)).length,
  ).toBeGreaterThan(0);
  expect(within(profile).queryByText("Example Lab A")).not.toBeInTheDocument();
  expect(
    within(profile).getByRole("link", { name: /scholar/ }),
  ).toHaveAttribute("href", "https://example.invalid/design-person-a/scholar");
  await user.click(screen.getByRole("button", { name: "Target context" }));
  const context = screen.getByRole("complementary", {
    name: "Research context",
  });
  expect(
    within(context).getByText("No included history objects."),
  ).toBeVisible();
  await user.click(
    within(context).getByRole("checkbox", { name: "Include history" }),
  );
  const historyLayer = within(context).getByRole("region", { name: "History" });
  expect(await within(historyLayer).findByText("Example Lab A")).toBeVisible();
  expect(
    within(historyLayer).getAllByText(/historical ·/).length,
  ).toBeGreaterThan(0);
  expect(
    within(context).getByRole("heading", { name: "Network" }),
  ).toBeVisible();
  await user.keyboard("{Escape}");
  expect(context).not.toBeVisible();
});

test("missing research service has an explicit retry, never a synthetic or directory fallback", async () => {
  const user = userEvent.setup();
  const client = researchFixtureClient();
  client.search = vi
    .fn()
    .mockRejectedValueOnce(new Error("Prepared store unavailable"))
    .mockResolvedValueOnce(await researchFixtureClient().search("absent"));
  render(
    <ResearchLibraryWorkspace client={client} active onDirectory={vi.fn()} />,
  );
  await user.type(screen.getByRole("textbox"), "absent");
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Prepared store unavailable",
  );
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No matches.")).toBeVisible();
  expect(screen.queryByText(/Fictional/)).not.toBeInTheDocument();
});

test("out-of-order search results and Escape do not change selection or open operations", async () => {
  const client = researchFixtureClient();
  const original = client.search;
  let finish!: (value: Awaited<ReturnType<typeof original>>) => void;
  client.search = vi
    .fn()
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockImplementation(original);
  render(
    <ResearchLibraryWorkspace client={client} active onDirectory={vi.fn()} />,
  );
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "slow" } });
  await waitFor(() => expect(client.search).toHaveBeenCalledTimes(1));
  fireEvent.change(input, { target: { value: "ReAct" } });
  await screen.findByRole("region", { name: "Matches" });
  finish(await original("absent"));
  expect(screen.getByRole("button", { name: "ReAct" })).toBeVisible();
  fireEvent.keyDown(input, { key: "Escape" });
  await waitFor(() => expect(input).toHaveValue(""));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("client rejects dataset/contract mismatch and external script URLs", async () => {
  const previous = globalThis.fetch;
  try {
    globalThis.fetch = vi.fn(
      async () =>
        new Response("{}", {
          headers: {
            "x-research-dataset": "synthetic",
            "x-read-contract": "ui-read.v0.1",
          },
        }),
    );
    await expect(createResearchClient().search("ReAct")).rejects.toThrow(
      /mismatch/,
    );
    globalThis.fetch = vi.fn(
      async () =>
        new Response("{}", {
          headers: {
            "x-research-dataset": "grounded",
            "x-read-contract": "other",
          },
        }),
    );
    await expect(createResearchClient().snapshot("id")).rejects.toThrow(
      /mismatch/,
    );
  } finally {
    globalThis.fetch = previous;
  }
  expect(safeExternalUrl("javascript:alert(1)")).toBeUndefined();
  expect(safeExternalUrl("https://user:password@example.com")).toBeUndefined();
  expect(safeExternalUrl("https://arxiv.org/abs/2210.03629")).toBe(
    "https://arxiv.org/abs/2210.03629",
  );
  expect(knownDate({ value: "2022", precision: "year" })).toBe("2022 (year)");
  expect(knownDate(null)).toBe("Unknown");
});
