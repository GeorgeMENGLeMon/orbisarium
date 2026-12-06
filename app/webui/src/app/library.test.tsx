import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";
import { LibraryWorkspace } from "../features/library/LibraryWorkspace";

test("Stream search occupies its heading row and preserves filters across navigation", async () => {
  const user = userEvent.setup();
  render(<App client={fixtureClient()} />);
  await screen.findByText("3 items");
  expect(
    screen.queryByRole("textbox", { name: "Search articles" }),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Search Stream" }));
  const search = screen.getByRole("textbox", { name: "Search articles" });
  expect(search.closest(".timeline-header")).not.toBeNull();
  await user.type(search, "Inference");
  await screen.findByText("1 item");
  await user.click(screen.getByRole("button", { name: "Library" }));
  await user.click(screen.getByRole("button", { name: "Stream" }));
  expect(screen.getByRole("textbox", { name: "Search articles" })).toHaveValue(
    "Inference",
  );
  await user.clear(search);
  await user.keyboard("{Escape}");
  expect(
    screen.queryByRole("textbox", { name: "Search articles" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Search Stream" })).toHaveFocus();
  expect(
    within(screen.getByRole("navigation")).queryByRole("button", {
      name: "Saved",
    }),
  ).not.toBeInTheDocument();
});

test("Library has a distinct loading failure and allows a retry", async () => {
  const client = fixtureClient();
  client.library = vi
    .fn()
    .mockRejectedValueOnce(new Error("Offline library"))
    .mockResolvedValue({
      items: [],
      total: 0,
      nextOffset: null,
      kinds: [],
      concepts: [],
    });
  render(<App client={client} />);
  await screen.findByText("3 items");
  fireEvent.click(screen.getByRole("button", { name: "Library" }));
  fireEvent.click(screen.getByRole("button", { name: "Directory" }));
  await screen.findByText("Offline library");
  fireEvent.click(screen.getByRole("button", { name: "Retry Library" }));
  await waitFor(() =>
    expect(screen.queryByText("Offline library")).not.toBeInTheDocument(),
  );
  expect(await screen.findByText("No matching entries.")).toBeVisible();
});

test("Library retains loaded pages while hidden instead of reloading its first page", async () => {
  vi.useFakeTimers();
  try {
    const client = fixtureClient();
    client.library = vi.fn(async (params: URLSearchParams) => ({
      items: [
        {
          id: params.has("offset") ? "second" : "first",
          name: params.has("offset") ? "Second concept" : "First concept",
          kind: "concept" as const,
          basis: "directory_topic" as const,
          targetIds: ["target"],
          labels: [],
          targetCount: 1,
          workCount: 0,
        },
      ],
      total: 2,
      nextOffset: params.has("offset") ? null : 1,
      kinds: [],
      concepts: [],
    }));
    const onSelectEvent = vi.fn();
    const view = render(
      <LibraryWorkspace
        client={client}
        active={false}
        onSelectEvent={onSelectEvent}
      />,
    );
    await act(() => vi.advanceTimersByTimeAsync(150));
    expect(client.library).not.toHaveBeenCalled();
    view.rerender(
      <LibraryWorkspace client={client} active onSelectEvent={onSelectEvent} />,
    );
    await act(() => vi.advanceTimersByTimeAsync(150));
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", { name: "Load more entries" }),
      ),
    );
    expect(
      screen.getByRole("button", { name: /Second concept/ }),
    ).toBeVisible();
    view.rerender(
      <LibraryWorkspace
        client={client}
        active={false}
        onSelectEvent={onSelectEvent}
      />,
    );
    await act(() => vi.advanceTimersByTimeAsync(150));
    view.rerender(
      <LibraryWorkspace client={client} active onSelectEvent={onSelectEvent} />,
    );
    await act(() => vi.advanceTimersByTimeAsync(150));
    expect(client.library).toHaveBeenCalledTimes(2);
    expect(
      screen.getByRole("button", { name: /Second concept/ }),
    ).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});
