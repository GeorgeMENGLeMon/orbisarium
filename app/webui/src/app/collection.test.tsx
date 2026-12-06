import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";
import { exampleEvents } from "../data/exampleEvents";

const ago = (hours: number) => new Date(Date.now() - hours * 3600000).toISOString();
const article = {
  eventId: null as string | null, title: "Synthetic listing", sourceId: "test", author: null,
  url: "https://example.invalid/listing", quality: "METADATA_ONLY", reason: "Only a listing",
  excerpt: "Fixture excerpt", importantReason: null as string | null,
  capturedAt: ago(1), updatedAt: null as string | null, publishedAt: ago(900) as string | null,
};
function setup() {
  const data = { articles: [
    { ...article, title: "Recent saved article", eventId: exampleEvents[0].id, quality: "FULL_TEXT", updatedAt: ago(2), saved: false, read: false },
    { ...article, title: "Important update", updatedAt: ago(100), importantReason: "Release" },
    { ...article, title: "Undated listing", publishedAt: null, sourceIds: ["test", "cross-listed"] },
    { ...article, title: "Partial date", publishedAt: ago(0).slice(0, 7), pdfUrl: "https://example.invalid/paper.pdf" },
    article,
  ], presets: [{ id: "test", name: "Synthetic source", url: article.url, enabled: true,
    status: "partial", error: "Feed incomplete", lastChecked: ago(1), lastSuccess: null, counts: { added: 2 } }],
    job: null as {id: string; status: string; processed: number; total: number; error: null} | null };
  const collection = { get: vi.fn(async () => structuredClone(data)),
    refresh: vi.fn(async () => { data.job = {id: "j", status: "running", processed: 1, total: 2, error: null}; }),
    cancel: vi.fn(async () => { data.job = null; }),
    toggle: vi.fn(async (_id: string, enabled: boolean) => { data.presets[0].enabled = enabled; }) };
  const client = { ...fixtureClient(), collection };
  const state = client.state;
  client.state = async (id, patch) => {
    const flags = await state(id, patch);
    Object.assign(data.articles.find(a => a.eventId === id) ?? {}, flags);
    return flags;
  };
  const reader = vi.spyOn(client, "reader");
  render(<App client={client} />);
  return { collection, reader };
}
it("uses publication/update windows, keeps old and undated items accessible, and separates metadata from Reader", async () => {
  const { reader } = setup();
  fireEvent.click(await screen.findByRole("button", {name: "Recent saved article"}));
  expect(await screen.findByRole("heading", {name: exampleEvents[0].title})).toBeVisible();
  expect(screen.queryByRole("button", {name: "Undated listing"})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "Important 14d"}));
  fireEvent.click(screen.getByRole("button", {name: "Important update"}));
  const pane = within(screen.getByRole("main", {name: "Reader"}));
  expect(pane.getByText("Only a listing")).toBeVisible();
  expect(pane.getByRole("link", {name: "Original source"})).toHaveAttribute("href", article.url);
  expect(pane.queryByText("Source text")).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "Other"}));
  expect(screen.getByRole("button", {name: "Undated listing"})).toBeVisible();
  expect(screen.getByRole("button", {name: article.title})).toBeVisible();
  expect(reader.mock.calls.every(([id]) => id === exampleEvents[0].id)).toBe(true);
  fireEvent.change(screen.getByLabelText("Filter by source"), {target: {value: "cross-listed"}});
  expect(screen.queryByRole("button", {name: article.title})).toBeNull();
  expect(screen.getByRole("button", {name: "Undated listing"})).toBeVisible();
  fireEvent.change(screen.getByLabelText("Filter by source"), {target: {value: ""}});
  fireEvent.change(screen.getByLabelText("Search collection"), {target: {value: "partial date"}});
  fireEvent.click(screen.getByRole("button", {name: "Partial date"}));
  expect(screen.getByRole("link", {name: "PDF"})).toHaveAttribute("href", "https://example.invalid/paper.pdf");
  expect(pane.getByText("Published: " + ago(0).slice(0, 7))).toBeVisible();
  fireEvent.click(screen.getByRole("button", {name: "Stream"}));
  expect(await screen.findByRole("button", {name: "Add article link"})).toBeVisible();
  expect(screen.getByRole("button", {name: "Activity"})).toBeVisible();
});
it("refreshes read and saved filters after using the original Reader controls", async () => {
  setup();
  const state = await screen.findByLabelText("Reading state");
  fireEvent.change(state, {target: {value: "unread"}});
  fireEvent.click(screen.getByRole("button", {name: "Recent saved article"}));
  await waitFor(() => expect(screen.queryByRole("button", {name: "Recent saved article"})).toBeNull());
  fireEvent.change(state, {target: {value: "saved"}});
  fireEvent.click(await screen.findByRole("button", {name: "Save article"}));
  expect(await screen.findByRole("button", {name: "Recent saved article"})).toBeVisible();
});
it("restores the unchanged Stream after a missing optional endpoint", async () => {
  render(<App client={{...fixtureClient(), collection: {
    get: async () => null, refresh: vi.fn(), cancel: vi.fn(), toggle: vi.fn(),
  }}}/>);
  expect(await screen.findByText("3 items")).toBeVisible();
  expect(screen.getByRole("button", {name: "Choose people and labs"})).toBeVisible();
  expect(screen.queryByRole("button", {name: "Collection"})).toBeNull();
});
it("reads back refresh, cancel and preset changes independently of article quality", async () => {
  const { collection } = setup();
  fireEvent.click(await screen.findByRole("button", {name: "Refresh collection"}));
  fireEvent.click(await screen.findByRole("button", {name: "Cancel refresh"}));
  expect(collection.cancel).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", {name: "Sources"}));
  const toggle = await screen.findByRole("checkbox", {name: "Synthetic source"});
  expect(screen.getByText("Feed incomplete")).toBeVisible();
  fireEvent.click(toggle);
  expect(collection.toggle).toHaveBeenCalledWith("test", false);
  expect(await screen.findByRole("checkbox", {name: "Synthetic source", checked: false})).toBeVisible();
});
