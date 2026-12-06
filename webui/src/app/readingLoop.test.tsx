import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";

describe("real reading loop interactions", () => {
  it("inspects evidence in the rail without replacing the reader", async () => {
    render(<App client={fixtureClient()} />);
    const heading = await screen.findByRole("heading", { name: /示例 A：Agent/ });
    fireEvent.click(screen.getByRole("button", { name: "View evidence" }));
    expect(await screen.findByRole("complementary", { name: "Evidence Inspector" })).toBeVisible();
    expect(heading).toBeVisible();
    expect(screen.getByText("No verifiable evidence yet")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Back to context" }));
    expect(await screen.findByRole("complementary", { name: "Sources and targets" })).toBeVisible();
  });

  it("opens a full target profile then returns to the same article", async () => {
    render(<App client={fixtureClient()} />);
    await screen.findByRole("heading", { name: /示例 A：Agent/ });
    fireEvent.click(screen.getAllByRole("button", { name: "View Example Lab A profile" })[0]);
    expect(await screen.findByRole("heading", { name: "Example Lab A" })).toBeVisible();
    expect(screen.getByText("Local activity")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Back to article" }));
    expect(await screen.findByRole("heading", { name: /示例 A：Agent/ })).toBeVisible();
  });

  it("saves and restores a selected text highlight", async () => {
    const client = fixtureClient();
    const { container, unmount } = render(<App client={client} />);
    await screen.findByRole("heading", { name: /示例 A：Agent/ });
    const paragraph = container.querySelector<HTMLElement>(".prose p[data-annotation-block]")!;
    expect(paragraph).toBeTruthy();
    const node = paragraph.firstChild!;
    const range = document.createRange();
    range.setStart(node, 0);
    range.setEnd(node, 4);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    fireEvent.mouseUp(paragraph);
    const highlight = await screen.findByRole("button", { name: "Highlight selection" });
    expect(node.isConnected).toBe(true);
    expect(container.querySelector(".prose p[data-annotation-block]")).toBe(paragraph);
    expect(selection.toString()).toBe(node.textContent!.slice(0, 4));
    fireEvent.click(highlight);
    await waitFor(() => expect(screen.getByText("1 saved highlights")).toBeVisible());
    unmount();
    render(<App client={client} />);
    expect(await screen.findByText("1 saved highlights")).toBeVisible();
  });

  it("explains why a selection spanning two blocks cannot be annotated", async () => {
    const { container } = render(<App client={fixtureClient()} />);
    await screen.findByRole("heading", { name: /示例 A：Agent/ });
    const paragraphs = container.querySelectorAll<HTMLElement>(".prose p[data-annotation-block]");
    const range = document.createRange();
    range.setStart(paragraphs[0].firstChild!, 0);
    range.setEnd(paragraphs[1].firstChild!, 4);
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(range);
    fireEvent.mouseUp(paragraphs[1]);
    expect(screen.getByText(/Cross-block selections are not supported/)).toBeVisible();
    expect(screen.queryByRole("toolbar", { name: "Text annotations" })).not.toBeInTheDocument();
  });
});
