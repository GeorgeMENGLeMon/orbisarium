import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";
import { exampleEvents } from "../data/exampleEvents";
import type { DiscoveryClient, Investigation } from "../api/discovery";
import { researchFixtureClient } from "../test/researchFixtureClient";

beforeEach(() => window.history.replaceState(null, "", "/"));

function scenario() {
  const run: Investigation = {
    id: "manual-run", kind: "investigation", status: "success",
    payload: { question: "Investigate memory correction", windowDays: 30, previousRunId: null },
    results: [], updated_at: "2026-10-15T00:00:00Z", created_at: "2026-10-15T00:00:00Z",
    draft: { id: "draft-one", runId: "manual-run", draft: {
      text: "## A falsifiable connection\n\nEvidence is incomplete; investigate correction propagation.",
      objectRefs: [], evidenceIds: [], sourceRefs: [],
    } },
    materials: [{ id: "material-one", runId: "manual-run", eventId: exampleEvents[0].id,
      object: { id: "document-one", kind: "document" }, documentVersionId: "v-one",
      sourceRefs: [], sourceUrl: "https://example.org/source", capturedAt: "2026-10-15T00:00:00Z", publishedAt: null }],
    proposals: [{ id: "proposal-one", kind: "research_connection", status: "pending_approval",
      draft: { text: "Does correction provenance improve retrieval?", rationale: "Compare a version-aware index.",
        falsification: "No improvement with equal token budgets.", objectRefs: [], evidenceIds: [], sourceRefs: [] },
      reviewHash: "a".repeat(64), decision: null }],
    businessCallCount: 9, approvalState: "pending_review", cancelRequested: false, events: [],
  };
  const commands: unknown[] = [];
  const discovery: DiscoveryClient = {
    capabilities: async () => ({enabled: true, runtime: "codex_python_sdk", model: "gpt-6.1-sol",
      reasoningEffort: "xhigh", automaticScheduling: false, maxBusinessCalls: 40, maxPublicCaptures: 20, timeoutSeconds: 1200}),
    create: async (input) => { commands.push(input); return {...run, status: "queued"}; },
    get: async () => structuredClone(run),
    material: async (_runId, versionId) => {
      if (versionId !== "v-one") throw new Error("Wrong cited source version");
      return {versionId, documentId: "document-one", contentHash: "b".repeat(64),
        text: "A captured earlier version, not the current Stream article.", nextOffset: null, offset: 0,
        totalCharacters: 62, sourceUrl: "https://example.org/source", verification: "source_bound_only"};
    },
    cancel: async () => {run.status = "interrupted"; run.cancelRequested = true; return structuredClone(run);},
    decide: async (id, decision, reviewHash) => {
      if (id !== "proposal-one" || reviewHash !== "a".repeat(64)) throw new Error("Wrong proposal version");
      run.proposals[0].decision = {state: decision === "approve" ? "kept_as_candidate" : "rejected", canonicalMutation: false};
      return run.proposals[0].decision;
    },
  };
  const client = fixtureClient();
  client.jobs = async () => ({items: [structuredClone(run)]});
  return {client, discovery, run, commands};
}

it("reads a durable investigation, reviews a candidate and returns to the same source", async () => {
  const s = scenario(), user = userEvent.setup();
  render(<App client={s.client} discoveryClient={s.discovery}/>);
  await screen.findByRole("heading", {name: exampleEvents[0].title});
  await user.click(screen.getByRole("button", {name: "Activity"}));
  await user.click(await screen.findByRole("button", {name: "Open investigation"}));
  expect(await screen.findByRole("heading", {name: "A falsifiable connection"})).toBeVisible();
  expect(screen.getByText("Does correction provenance improve retrieval?")).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Approve proposal"}));
  expect(await screen.findByText("Kept as candidate · not a verified fact")).toBeVisible();
  expect(screen.queryByRole("button", {name: "Approve proposal"})).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", {name: "Back to article"}));
  expect(await screen.findByRole("heading", {name: exampleEvents[0].title})).toBeVisible();
});

it("starts only on an explicit action and continues with the durable parent ID", async () => {
  const s = scenario(), user = userEvent.setup();
  render(<App client={s.client} discoveryClient={s.discovery}/>);
  await screen.findByRole("heading", {name: exampleEvents[0].title});
  expect(s.commands).toEqual([]);
  await user.click(screen.getByRole("button", {name: "Activity"}));
  await user.click(await screen.findByRole("button", {name: "Open investigation"}));
  await user.click(screen.getByRole("button", {name: "Continue investigation"}));
  await user.clear(screen.getByRole("textbox", {name: "Research question"}));
  await user.type(screen.getByRole("textbox", {name: "Research question"}), "Check independent correction evaluations");
  await user.click(screen.getByRole("button", {name: "Start investigation"}));
  await waitFor(() => expect(s.commands).toEqual([{
    question: "Check independent correction evaluations", windowDays: 30, previousRunId: "manual-run",
  }]));
});

it("cancels an active run without claiming that a draft is complete", async () => {
  const s = scenario(), user = userEvent.setup();
  s.run.status = "running"; s.run.draft = null; s.run.proposals = [];
  render(<App client={s.client} discoveryClient={s.discovery}/>);
  await screen.findByRole("heading", {name: exampleEvents[0].title});
  await user.click(screen.getByRole("button", {name: "Activity"}));
  await user.click(await screen.findByRole("button", {name: "Open investigation"}));
  expect(await screen.findByText("No saved draft yet")).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Cancel investigation"}));
  await waitFor(() => expect(s.run.cancelRequested).toBe(true));
  expect(screen.queryByRole("heading", {name: "A falsifiable connection"})).not.toBeInTheDocument();
});

it("defers formal approvals during an active investigation but leaves rejection available", async () => {
  const s = scenario(), user = userEvent.setup();
  s.run.canonicalApprovalDeferred = true;
  s.run.proposals[0].kind = "research_question";
  render(<App client={s.client} discoveryClient={s.discovery}/>);
  await screen.findByRole("heading", {name: exampleEvents[0].title});
  await user.click(screen.getByRole("button", {name: "Activity"}));
  await user.click(await screen.findByRole("button", {name: "Open investigation"}));
  expect(await screen.findByRole("button", {name: "Approve proposal"})).toBeDisabled();
  expect(screen.getByRole("button", {name: "Reject proposal"})).toBeEnabled();
  expect(screen.getByText("Formal approval is available after the active investigation finishes.")).toBeVisible();
});

it("opens the cited immutable version instead of the current Stream version", async () => {
  const s = scenario(), user = userEvent.setup();
  render(<App client={s.client} discoveryClient={s.discovery}/>);
  await screen.findByRole("heading", {name: exampleEvents[0].title});
  await user.click(screen.getByRole("button", {name: "Activity"}));
  await user.click(await screen.findByRole("button", {name: "Open investigation"}));
  await user.click(await screen.findByRole("button", {name: "Read captured source"}));
  expect(await screen.findByText("A captured earlier version, not the current Stream article.")).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Back to investigation"}));
  expect(await screen.findByRole("heading", {name: "A falsifiable connection"})).toBeVisible();
});

it("dismisses the narrow Context overlay when opening its cited source", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({matches: query.includes("max-width")}));
  try {
    const s = scenario(), user = userEvent.setup();
    render(<App client={s.client} discoveryClient={s.discovery}/>);
    await screen.findByRole("heading", {name: exampleEvents[0].title});
    await user.click(screen.getByRole("button", {name: "Activity"}));
    await user.click(await screen.findByRole("button", {name: "Open investigation"}));
    await user.click(await screen.findByRole("button", {name: "Read captured source"}));
    expect(await screen.findByText("A captured earlier version, not the current Stream article.")).toBeVisible();
    expect(screen.queryByRole("complementary", {name: "Investigation context"})).not.toBeInTheDocument();
  } finally {vi.unstubAllGlobals();}
});

it("restores the investigation after reload without starting another model task", async () => {
  const s = scenario(), user = userEvent.setup();
  const first = render(<App client={s.client} discoveryClient={s.discovery}/>);
  await screen.findByRole("heading", {name: exampleEvents[0].title});
  await user.click(screen.getByRole("button", {name: "Activity"}));
  await user.click(await screen.findByRole("button", {name: "Open investigation"}));
  await screen.findByRole("heading", {name: "A falsifiable connection"});
  first.unmount();
  render(<App client={s.client} discoveryClient={s.discovery}/>);
  expect(await screen.findByRole("heading", {name: "A falsifiable connection"})).toBeVisible();
  expect(s.commands).toEqual([]);
});

it("opens a related grounded object in the existing Library and returns to research", async () => {
  const s = scenario(), user = userEvent.setup(), research = researchFixtureClient();
  s.run.draft!.draft.objectRefs = [{id: "fixture_concept_react", kind: "concept"}];
  render(<App client={s.client} discoveryClient={s.discovery} researchClient={research}/>);
  await screen.findByRole("heading", {name: exampleEvents[0].title});
  await user.click(screen.getByRole("button", {name: "Activity"}));
  await user.click(await screen.findByRole("button", {name: "Open investigation"}));
  await user.click(await screen.findByRole("button", {name: "Open ReAct in Library"}));
  expect(await screen.findByRole("heading", {name: "ReAct"})).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Stream"}));
  expect(await screen.findByRole("heading", {name: "A falsifiable connection"})).toBeVisible();
});

it("returns to the outgoing article scroll position instead of its stale saved state", async () => {
  const s = scenario(), user = userEvent.setup();
  // JSDOM has no layout; model a visible viewport before the initial restore.
  const height = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientHeight");
  Object.defineProperty(HTMLElement.prototype, "clientHeight", {configurable: true, get: () => 600});
  try {
    const {container} = render(<App client={s.client} discoveryClient={s.discovery}/>);
    await screen.findByRole("heading", {name: exampleEvents[0].title});
    const article = container.querySelector<HTMLElement>("article.reader-scroll")!;
    article.scrollTop = 430;
    fireEvent.scroll(article);
    await user.click(screen.getByRole("button", {name: "Activity"}));
    await user.click(await screen.findByRole("button", {name: "Open investigation"}));
    await screen.findByRole("heading", {name: "A falsifiable connection"});
    await user.click(screen.getByRole("button", {name: "Back to article"}));
    await screen.findByRole("heading", {name: exampleEvents[0].title});
    expect(container.querySelector<HTMLElement>("article.reader-scroll")!.scrollTop).toBe(430);
  } finally {
    if (height) Object.defineProperty(HTMLElement.prototype, "clientHeight", height);
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientHeight;
  }
});
