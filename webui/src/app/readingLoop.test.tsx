import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";

describe("real reading loop interactions", () => {
  it("inspects evidence in the rail without replacing the reader", async () => {
    render(<App client={fixtureClient()} />);
    const heading = await screen.findByRole("heading", { name: /示例 A：Agent/ });
    fireEvent.click(screen.getByRole("button", { name: "查看证据" }));
    expect(await screen.findByRole("complementary", { name: "证据检查" })).toBeVisible();
    expect(heading).toBeVisible();
    expect(screen.getByText("尚无可核验证据")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "返回上下文" }));
    expect(await screen.findByRole("complementary", { name: "来源与目标" })).toBeVisible();
  });

  it("opens a full target profile then returns to the same article", async () => {
    render(<App client={fixtureClient()} />);
    await screen.findByRole("heading", { name: /示例 A：Agent/ });
    fireEvent.click(screen.getAllByRole("button", { name: "查看 Example Lab A 的档案" })[0]);
    expect(await screen.findByRole("heading", { name: "Example Lab A" })).toBeVisible();
    expect(screen.getByText("近期动态")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "返回研究文章" }));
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
    fireEvent.click(await screen.findByRole("button", { name: "高亮所选" }));
    await waitFor(() => expect(screen.getByText("已保存 1 处高亮")).toBeVisible());
    unmount();
    render(<App client={client} />);
    expect(await screen.findByText("已保存 1 处高亮")).toBeVisible();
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
    expect(screen.getByText(/跨段选区暂不支持/)).toBeVisible();
    expect(screen.queryByRole("toolbar", { name: "文本批注" })).not.toBeInTheDocument();
  });
});
