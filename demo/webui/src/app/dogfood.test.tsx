import { render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";
import { exampleEvents } from "../data/exampleEvents";

it("persists selection and saved state across a remount", async () => {
  const client = fixtureClient();
  const user = userEvent.setup();
  const first = render(<App client={client} />);
  await screen.findByRole("heading", { name: exampleEvents[0].title });
  await user.click(
    screen.getByRole("button", { name: exampleEvents[1].title }),
  );
  await screen.findByRole("heading", { name: exampleEvents[1].title });
  await user.click(screen.getByRole("button", { name: "Save article" }));
  await screen.findByRole("button", { name: "Unsave article" });
  first.unmount();
  render(<App client={client} />);
  await screen.findByRole("heading", { name: exampleEvents[1].title });
  expect(screen.getByRole("button", { name: "Unsave article" })).toBeVisible();
});
it("has an actionable backend failure state without showing fixtures", async () => {
  const client = fixtureClient();
  client.timeline = async () => {
    throw new Error("Backend unavailable");
  };
  render(<App client={client} />);
  await screen.findByRole("alert");
  expect(screen.getByText("Backend unavailable")).toBeVisible();
  expect(screen.queryByText("Demo data")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
});
it("filters by search and does not lose the selected reader", async () => {
  const user = userEvent.setup();
  render(<App client={fixtureClient()} />);
  await screen.findByRole("heading", { name: exampleEvents[0].title });
  await user.click(screen.getByRole("button", { name: "Search Stream" }));
  await user.type(
    screen.getByRole("textbox", { name: "Search articles" }),
    "Inference",
  );
  await waitFor(() => expect(screen.getByText("1 item")).toBeVisible());
  expect(
    screen.getByRole("heading", { name: exampleEvents[0].title }),
  ).toBeVisible();
});

it("restores a selected article outside the first timeline page", async () => {
  const client = fixtureClient();
  const timeline = client.timeline;
  client.timeline = async (params) => ({
    ...(await timeline(params)),
    items: [],
    selectedId: exampleEvents[1].id,
    total: 3,
  });
  render(<App client={client} />);
  expect(
    await screen.findByRole("heading", { name: exampleEvents[1].title }),
  ).toBeVisible();
});

it("retries a failed reader request without changing the selected event", async () => {
  const client = fixtureClient(),
    reader = client.reader;
  let first = true;
  client.reader = async (id) => {
    if (first) {
      first = false;
      throw new Error("Reader unavailable");
    }
    return reader(id);
  };
  render(<App client={client} />);
  await screen.findByText("Reader unavailable");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(
    await screen.findByRole("heading", { name: exampleEvents[0].title }),
  ).toBeVisible();
});

it("removes an unbookmarked item from the saved timeline but keeps its reader", async () => {
  const client = fixtureClient();
  await client.state(exampleEvents[0].id, { saved: true });
  const user = userEvent.setup();
  render(<App client={client} />);
  await screen.findByRole("heading", { name: exampleEvents[0].title });
  await user.click(
    screen.getAllByRole("button", { name: "Saved" })[0],
  );
  await waitFor(() => expect(screen.getByText("1 item")).toBeVisible());
  await user.click(screen.getByRole("button", { name: "Unsave article" }));
  await waitFor(() => expect(screen.getByText("0 items")).toBeVisible());
  expect(
    screen.getByRole("heading", { name: exampleEvents[0].title }),
  ).toBeVisible();
});

it("restores scroll only after the article has been committed to the DOM", async () => {
  const client = fixtureClient();
  await client.state(exampleEvents[0].id, {selected:true,position:350});
  const positions = new WeakMap<HTMLElement, number>();
  const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollTop');
  Object.defineProperty(HTMLElement.prototype, 'scrollTop', {
    configurable:true,
    get() {return positions.get(this) || 0;},
    set(value) {positions.set(this,this.querySelector('.prose') ? value : 0);},
  });
  vi.spyOn(HTMLElement.prototype,'clientHeight','get').mockReturnValue(800);
  vi.spyOn(window,'requestAnimationFrame').mockImplementation(callback => {callback(0); return 1;});
  const screenView = render(<App client={client}/>);
  try {
    await screen.findByRole('heading',{name:exampleEvents[0].title});
    await waitFor(() => expect(screenView.container.querySelector('.reader-scroll')?.scrollTop).toBe(350));
  } finally {
    screenView.unmount();
    vi.restoreAllMocks();
    if (original) Object.defineProperty(HTMLElement.prototype,'scrollTop',original);
    else Reflect.deleteProperty(HTMLElement.prototype,'scrollTop');
  }
});
