import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";
import { exampleEvents } from "../data/exampleEvents";

afterEach(() => window.history.replaceState(null, "", "/"));

it("opens a stable event deep link instead of the previous selected article", async () => {
  const client = fixtureClient();
  await client.state(exampleEvents[0].id, { selected: true });
  window.history.replaceState(null, "", `/?event=${exampleEvents[1].id}`);
  render(<App client={client} />);
  expect(await screen.findByRole("heading", { name: exampleEvents[1].title })).toBeVisible();
});

it("opens a recovered source link inside the existing Reader without a new tab", async () => {
  const client = fixtureClient();
  const read = client.reader;
  client.reader = vi.fn(async (id) => {
    const item = await read(id);
    return id === exampleEvents[0].id ? { ...item, origin: "historical_recovery",
      body: `# Recovered trail\n\n[Read stored source](?event=${exampleEvents[1].id})`,
      sourceUrl: null } : item;
  });
  render(<App client={client} />);
  const link = await screen.findByRole("link", { name: "Read stored source" });
  expect(link).not.toHaveAttribute("target", "_blank");
  await userEvent.click(link);
  expect(await screen.findByRole("heading", { name: exampleEvents[1].title })).toBeVisible();
  await waitFor(() => expect(client.reader).toHaveBeenCalledWith(exampleEvents[1].id));
});
