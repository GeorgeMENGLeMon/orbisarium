import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { EntityRelationView, LocalNeighborhood } from "../../api/research";
import { researchFixtureClient } from "../../test/researchFixtureClient";
import type { GraphEntry } from "./entry-context";

const centerId = "atlas_person_tri_dao";
const graph = () => import("./index");

beforeEach(() => {
  vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ measureText: (s: string) => ({ width: s.length * 7 }) } as CanvasRenderingContext2D);
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value: vi.fn(function (this: HTMLDialogElement) { this.setAttribute("open", ""); }) },
    close: { configurable: true, value: vi.fn(function (this: HTMLDialogElement) { this.removeAttribute("open"); }) },
  });
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

test("entry buttons are absent without a provider; Snapshot inherits the supplied scope", async () => {
  const { GraphButton, GraphEntries, EntityGraphEntry } = await graph();
  const { Snapshot } = await import("../library/ResearchLibraryWorkspace");
  const client = researchFixtureClient();
  const snapshot = await client.snapshot(centerId);
  const entry = { center: snapshot.ref, label: snapshot.displayName, client, scope: "local" as const };
  const view = render(<><GraphButton entry={entry} /><EntityGraphEntry snapshot={snapshot} client={client} /></>);
  expect(screen.queryByRole("button", { name: "Relations" })).not.toBeInTheDocument();
  const open = vi.fn();
  view.rerender(<GraphEntries open={open} scope="local"><Snapshot snapshot={snapshot} client={client} onEntity={vi.fn()} onEvidence={vi.fn()} onSource={vi.fn()} /></GraphEntries>);
  await userEvent.click(screen.getByRole("button", { name: "Relations" }));
  expect(open).toHaveBeenCalledWith(entry);
});

test("version pinning requires matching canonical arXiv identity", async () => {
  const { versionedUrl, paperSource } = await graph();
  expect(versionedUrl("https://arxiv.org/abs/2210.03629", "arXiv:2210.03629v3")).toBe("https://arxiv.org/abs/2210.03629v3");
  expect(versionedUrl("https://arxiv.org/abs/2301.00001", "arXiv:2210.03629v3")).toBe("https://arxiv.org/abs/2301.00001");
  expect(versionedUrl("https://arxiv.org/abs/2210.03629", null)).toBe("https://arxiv.org/abs/2210.03629");
  const client = researchFixtureClient();
  expect(paperSource(await client.snapshot(centerId))).toBeNull();
});

test("Library exposes Back to graph only while a resume callback exists", async () => {
  const { GraphEntries, GraphReturn } = await graph();
  const { ResearchLibraryWorkspace } = await import("../library/ResearchLibraryWorkspace");
  const resume = vi.fn(); const client = researchFixtureClient();
  const view = render(<GraphReturn />);
  expect(screen.queryByRole("button", { name: "Back to graph" })).not.toBeInTheDocument();
  view.rerender(<GraphEntries open={vi.fn()}><GraphReturn /></GraphEntries>);
  expect(screen.queryByRole("button", { name: "Back to graph" })).not.toBeInTheDocument();
  view.rerender(<GraphEntries open={vi.fn()} resume={resume}><ResearchLibraryWorkspace client={client} active onDirectory={vi.fn()} openRequest={{ id: centerId, sequence: 1 }} /></GraphEntries>);
  const button = await screen.findByRole("button", { name: "Back to graph" });
  expect(button.closest(".research-detail-actions")).not.toBeNull();
  await userEvent.click(button);
  expect(resume).toHaveBeenCalledOnce();
});

test("real Library evidence pins the original source to its matching arXiv version", async () => {
  const { ResearchEvidence } = await import("../library/ResearchLibraryWorkspace");
  const client = researchFixtureClient();
  render(<ResearchEvidence id="fixture_evidence_react_method" client={client} onBack={vi.fn()} onSource={vi.fn()} />);
  expect(await screen.findByRole("link", { name: "Open original source" })).toHaveAttribute("href", "https://arxiv.org/abs/2210.03629v3");
});

async function neighborhoodFixture() {
  const client = researchFixtureClient();
  const center = await client.snapshot(centerId);
  const neighbor = await client.snapshot("fixture_work_arxiv_2210_03629");
  const relation = await client.relation("relation_fixture_assertion_react_describes_method_r1");
  const supported: EntityRelationView = { ...relation, id: "backed", from: center.ref, to: neighbor.ref };
  const weak: EntityRelationView = { ...supported, id: "weak", verification: { ...supported.verification, state: "candidate", basis: "not_reviewed" } };
  const base = await client.neighborhood(centerId);
  const neighborhood: LocalNeighborhood = { ...base, query: { ...base.query, nodeLimit: 20 }, nodes: [center, neighbor].map(snapshot => ({ object: snapshot.ref, primaryGroup: "core", memberships: ["core"], hopCount: snapshot === center ? 0 : 1, inclusionReason: "Test-only recorded relation", relationContext: [] })), relationIds: [supported.id, weak.id] };
  client.neighborhood = vi.fn(async () => structuredClone(neighborhood));
  const readRelation = client.relation;
  client.relation = vi.fn(async (id, signal) => id === "backed" ? structuredClone(supported) : id === "weak" ? structuredClone(weak) : readRelation(id, signal));
  return { client, center, neighbor, neighborhood };
}

test("all reads use the injected client; unsupported candidates never trigger a fetch", async () => {
  const { GraphModal } = await graph();
  const { client, center } = await neighborhoodFixture();
  const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
  const memories = new Map();
  render(<GraphModal entry={{ center: center.ref, label: center.displayName, client, scope: "local" }} memories={memories} onClose={vi.fn()} onPaper={vi.fn()} />);
  await screen.findByRole("group", { name: "Relationship canvas" });
  expect(client.neighborhood).toHaveBeenCalledWith(centerId, false, expect.any(AbortSignal));
  expect(document.querySelector('[data-edge-id="backed"]')).toBeInTheDocument();
  expect(document.querySelector('[data-edge-id="weak"]')).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalled();
  expect([...memories.values()][0].candidates).toBe(false);
});

test("candidate reads require explicit opt-in through the optional client capability", async () => {
  const { GraphModal } = await graph();
  const { client, center, neighborhood } = await neighborhoodFixture();
  const neighborhoodCandidates = vi.fn(async () => structuredClone(neighborhood));
  render(<GraphModal entry={{ center: center.ref, label: center.displayName, client: { ...client, neighborhoodCandidates }, scope: "reviewed" }} memories={new Map()} onClose={vi.fn()} onPaper={vi.fn()} />);
  const checkbox = await screen.findByRole("checkbox", { name: "Include exploratory links" });
  expect(neighborhoodCandidates).not.toHaveBeenCalled();
  await userEvent.click(checkbox);
  await waitFor(() => expect(document.querySelector('[data-edge-id="weak"]')).toBeInTheDocument());
  expect(neighborhoodCandidates).toHaveBeenCalledWith(centerId, expect.any(AbortSignal));
  await userEvent.click(checkbox);
  await waitFor(() => expect(document.querySelector('[data-edge-id="weak"]')).not.toBeInTheDocument());
});

test("native modal traps focus, restores its opener and retains selection and camera on reopen", async () => {
  const { GraphModal } = await graph();
  const { client, center } = await neighborhoodFixture();
  const memories = new Map(); const close = vi.fn();
  const opener = document.createElement("button"); document.body.append(opener); opener.focus();
  const props = { entry: { center: center.ref, label: center.displayName, client, scope: "reviewed" as const }, memories, onClose: close, onPaper: vi.fn() };
  const view = render(<GraphModal {...props} />);
  const canvas = await screen.findByRole("group", { name: "Relationship canvas" });
  fireEvent.keyDown(canvas, { key: "+" });
  const camera = canvas.getAttribute("data-camera");
  await userEvent.click(document.querySelector(`[data-node-id="${centerId}"]`)!);
  await screen.findByRole("heading", { name: center.displayName });
  const dialog = screen.getByRole("dialog");
  const first = within(dialog).getByRole("button", { name: "Open connections", hidden: true });
  first.focus(); fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
  expect(dialog.contains(document.activeElement)).toBe(true);
  view.unmount(); expect(opener).toHaveFocus();
  render(<GraphModal {...props} />);
  expect(await screen.findByRole("group", { name: "Relationship canvas" })).toHaveAttribute("data-camera", camera);
  expect(document.querySelector(`[data-node-id="${centerId}"]`)).toHaveAttribute("aria-pressed", "true");
  fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));
  expect(close).toHaveBeenCalledOnce();
  opener.remove();
});

test("narrow inspector makes the canvas inert and returns focus on back", async () => {
  vi.mocked(matchMedia).mockReturnValue({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() } as unknown as MediaQueryList);
  const { GraphModal } = await graph();
  const { client, center } = await neighborhoodFixture();
  render(<GraphModal entry={{ center: center.ref, label: center.displayName, client, scope: "local" }} memories={new Map()} onClose={vi.fn()} onPaper={vi.fn()} />);
  const canvas = await screen.findByRole("group", { name: "Relationship canvas" });
  await userEvent.click(document.querySelector(`[data-node-id="${centerId}"]`)!);
  expect(canvas.closest("section")).toHaveAttribute("inert");
  expect(screen.getByRole("heading", { name: "Object" })).toHaveFocus();
  await userEvent.click(screen.getByRole("button", { name: "Back to graph canvas" }));
  expect(canvas.closest("section")).not.toHaveAttribute("inert");
  expect(canvas).toHaveFocus();
});

test("modal renders without optional browser APIs in non-visual hosts", async () => {
  vi.stubGlobal("matchMedia", undefined);
  vi.stubGlobal("ResizeObserver", undefined);
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value: undefined },
    close: { configurable: true, value: undefined },
  });
  const { GraphModal } = await graph();
  const { client, center } = await neighborhoodFixture();
  const onClose = vi.fn();
  const view = render(<GraphModal entry={{ center: center.ref, label: center.displayName, client, scope: "local" }} memories={new Map()} onClose={onClose} onPaper={vi.fn()} />);
  await screen.findByRole("group", { name: "Relationship canvas" });
  expect(screen.getByRole("dialog", { name: "Local Graph" })).toHaveAttribute("open");
  await userEvent.click(screen.getByRole("button", { name: "Close graph" }));
  expect(onClose).toHaveBeenCalledOnce();
  view.unmount();
});

async function renderDocumentGraph(onDocument: NonNullable<GraphEntry["onDocument"]>) {
  const { GraphModal } = await graph();
  const client = researchFixtureClient();
  const snapshot = await client.snapshot("fixture_document_react_guide");
  const base = await client.neighborhood(centerId);
  client.neighborhood = vi.fn(async () => ({
    ...base, center: snapshot.ref, relationIds: [],
    nodes: [{ ...base.nodes[0], object: snapshot.ref }],
  }));
  const onClose = vi.fn();
  const view = render(<GraphModal entry={{ center: snapshot.ref, label: snapshot.displayName, client, scope: "local", onDocument }} memories={new Map()} onClose={onClose} onPaper={vi.fn()} />);
  await screen.findByRole("group", { name: "Relationship canvas" });
  await userEvent.click(document.querySelector(`[data-node-id="${snapshot.ref.id}"]`)!);
  return { ...view, onClose, snapshot, button: screen.getByRole("button", { name: "Open article" }) };
}

test("document navigation awaits success and suppresses repeated clicks while pending", async () => {
  let resolve!: (value: boolean) => void;
  const result = new Promise<boolean>(done => { resolve = done; });
  const onDocument = vi.fn(() => result);
  const { button, onClose, snapshot } = await renderDocumentGraph(onDocument);
  await userEvent.click(button);
  expect(onDocument).toHaveBeenCalledWith(snapshot.ref.id);
  expect(onClose).not.toHaveBeenCalled();
  expect(button).toBeDisabled();
  expect(button).toHaveAttribute("aria-busy", "true");
  fireEvent.click(button);
  expect(onDocument).toHaveBeenCalledOnce();
  await act(async () => { resolve(true); });
  expect(onClose).toHaveBeenCalledOnce();
});

test.each([false, true])("document navigation reports false without closing (async=%s)", async asynchronous => {
  const onDocument = vi.fn(() => asynchronous ? Promise.resolve(false) : false);
  const { button, onClose } = await renderDocumentGraph(onDocument);
  await userEvent.click(button);
  expect(await screen.findByRole("alert")).toHaveTextContent(/could not be opened.*try again/i);
  expect(onClose).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog")).toHaveAttribute("open");
  expect(button).toBeEnabled();
});

test("a rejected document lookup stays open, reports the cause in the narrow inspector and permits retry", async () => {
  vi.mocked(matchMedia).mockReturnValue({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() } as unknown as MediaQueryList);
  const onDocument = vi.fn<NonNullable<GraphEntry["onDocument"]>>(() => {
    const rejection = Promise.reject(new Error("Document lookup unavailable"));
    void rejection.catch(() => {});
    return rejection;
  });
  const { button, onClose, snapshot } = await renderDocumentGraph(onDocument);
  const canvas = screen.getByRole("group", { name: "Relationship canvas" });
  const camera = canvas.getAttribute("data-camera");
  await userEvent.click(button);
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(/document lookup unavailable.*try again/i);
  expect(alert.closest(".kg-inspector")).not.toBeNull();
  expect(onClose).not.toHaveBeenCalled();
  expect(button).toBeEnabled();
  expect(canvas).toHaveAttribute("data-camera", camera);
  expect(document.querySelector(`[data-node-id="${snapshot.ref.id}"]`)).toHaveAttribute("aria-pressed", "true");
  onDocument.mockImplementationOnce(async () => true);
  await userEvent.click(button);
  expect(onClose).toHaveBeenCalledOnce();
});

test("a successful synchronous document callback remains compatible", async () => {
  const { button, onClose } = await renderDocumentGraph(() => true);
  await userEvent.click(button);
  expect(onClose).toHaveBeenCalledOnce();
});

test("an unmounted graph ignores a late document navigation result", async () => {
  let resolve!: (value: boolean) => void;
  const result = new Promise<boolean>(done => { resolve = done; });
  const { button, onClose, unmount } = await renderDocumentGraph(() => result);
  await userEvent.click(button);
  unmount();
  await act(async () => { resolve(true); });
  expect(onClose).not.toHaveBeenCalled();
});
