import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ArrivalList } from "./ArrivalList";

const logo = "/api/v1/workbench/reading-stream/logos/azure";
const pending = [
  { id: "a", publisher: "Azure", avatarUrl: null },
  { id: "b", publisher: "Azure", avatarUrl: logo },
  { id: "c", publisher: "MIT", avatarUrl: "https://not-a-source.invalid/logo" },
  { id: "d", publisher: "arXiv", avatarUrl: null },
  { id: "e", publisher: "Orbisarium", avatarUrl: null },
];
const row = (id: string) => <div key={id} data-arrival-id={id}><button>{id}</button></div>;
const rows = (ids: string[]) => ids.map(row);
afterEach(() => vi.unstubAllGlobals());

it("counts articles and distinct publishers separately, chooses a real supplied logo, and handles a failed asset", () => {
  render(<ArrivalList pending={pending} busy={false} onReveal={vi.fn()}>{row("old")}</ArrivalList>);
  const notice = screen.getByTestId("stream-arrivals");
  expect(notice).toHaveAccessibleName(/5 篇/);
  expect(notice).toHaveAccessibleDescription(/Azure、MIT、arXiv、Orbisarium/);
  expect(within(notice).getByText("+1")).toBeVisible();
  expect(notice.querySelectorAll("img")).toHaveLength(1);
  const img = notice.querySelector("img")!;
  expect(img).toHaveAttribute("src", logo);
  fireEvent.error(img);
  expect(notice.querySelector("img")).toBeNull();
  expect(within(notice).getByTitle("Azure")).toHaveTextContent("A");
  expect(notice).not.toHaveTextContent(/今日|刚刚|最新/);
});

it("makes one explicit request, waits for committed rows and keeps the reader's focus", async () => {
  let resolve!: () => void;
  const reveal = vi.fn(() => new Promise<void>(done => { resolve = done; }));
  const view = (applied: boolean, busy: boolean) => <>
    <textarea aria-label="阅读笔记" />
    <ArrivalList busy={busy} onReveal={reveal} pending={applied ? [] : pending}>
      {rows(applied ? ["a", "old", "b", "c", "d", "e"] : ["old"])}
    </ArrivalList></>;
  const { rerender } = render(view(false, true));
  const notice = screen.getByTestId("stream-arrivals");
  fireEvent.click(notice);
  expect(reveal).not.toHaveBeenCalled();
  rerender(view(false, false));
  const note = screen.getByRole("textbox");
  note.focus();
  expect(fireEvent.mouseDown(notice)).toBe(false);
  fireEvent.click(notice);
  fireEvent.click(notice);
  expect(reveal).toHaveBeenCalledTimes(1);
  expect(notice).toHaveAttribute("aria-busy", "true");
  expect(screen.queryByText("a")).toBeNull();
  rerender(view(true, true));
  await act(async () => { resolve(); });
  expect(note).toHaveFocus();
  expect(screen.queryByTestId("stream-arrivals")).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent("已展开 5 篇");
  expect(screen.getByText("old")).toBeInTheDocument();
});

it("keeps a failed request retryable; only returns focus to the list when the focused trigger disappears", async () => {
  const reveal = vi.fn().mockRejectedValueOnce(new Error("not saved")).mockResolvedValue(undefined);
  const { rerender } = render(<ArrivalList pending={pending} busy={false} onReveal={reveal}>{row("old")}</ArrivalList>);
  const trigger = screen.getByTestId("stream-arrivals");
  trigger.focus();
  await act(async () => { fireEvent.click(trigger); });
  expect(trigger).toHaveFocus();
  expect(trigger).not.toHaveAttribute("aria-busy", "true");
  expect(screen.getByRole("status")).not.toHaveTextContent("已展开");
  await act(async () => {
    fireEvent.click(trigger);
    rerender(<ArrivalList pending={[]} busy={false} onReveal={reveal}>{rows(["old","a","b","c","d","e"])}</ArrivalList>);
  });
  expect(reveal).toHaveBeenCalledTimes(2);
  expect(screen.getByRole("group", { name: "文章条目" })).toHaveFocus();
});

it("does not announce a reveal on initial load, refresh, or filter change", () => {
  const reveal = vi.fn();
  const { rerender } = render(<ArrivalList pending={pending} busy={false} onReveal={reveal}>{row("old")}</ArrivalList>);
  rerender(<ArrivalList pending={null} busy={false} onReveal={reveal}>{row("a")}</ArrivalList>);
  expect(screen.queryByTestId("stream-arrivals")).toBeNull();
  rerender(<ArrivalList pending={[]} busy={false} onReveal={reveal}>{rows(["old","a","b","c","d","e"])}</ArrivalList>);
  expect(screen.getByRole("status")).toBeEmptyDOMElement();
  expect(reveal).not.toHaveBeenCalled();
});
