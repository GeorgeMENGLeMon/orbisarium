import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";
import { exampleEvents } from "../data/exampleEvents";

it("applies multiple targets together without replacing the selected reader", async () => {
  const user = userEvent.setup();
  render(<App client={fixtureClient()} />);
  await screen.findByRole("heading", { name: exampleEvents[0].title });
  const trigger = screen.getByRole("button", { name: "选择关注人物与 Lab" });
  await user.click(trigger);
  await user.click(
    screen.getByRole("checkbox", { name: /Example Researcher B/ }),
  );
  expect(screen.getByText("3 条")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "取消" }));
  expect(trigger).toHaveFocus();
  expect(screen.getByText("3 条")).toBeVisible();
  await user.click(trigger);
  expect(
    screen.getByRole("checkbox", { name: /Example Researcher B/ }),
  ).not.toBeChecked();
  await user.click(
    screen.getByRole("checkbox", { name: /Example Researcher B/ }),
  );
  await user.click(screen.getByRole("checkbox", { name: /Example Lab C/ }));
  await user.click(screen.getByRole("button", { name: "应用关注" }));
  await waitFor(() => expect(screen.getByText("2 条")).toBeVisible());
  expect(
    screen.getByRole("heading", { name: exampleEvents[0].title }),
  ).toBeVisible();
  expect(
    screen.queryByRole("button", { name: exampleEvents[0].title }),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "移除 Example Lab C" }));
  await waitFor(() => expect(screen.getByText("1 条")).toBeVisible());
  await user.click(
    screen.getByRole("button", { name: "移除 Example Researcher B" }),
  );
  await waitFor(() => expect(screen.getByText("3 条")).toBeVisible());
});

it("supports searching, Escape and keyboard focus in the anchored selector", async () => {
  const user = userEvent.setup();
  render(<App client={fixtureClient()} />);
  await screen.findByText("3 条");
  const trigger = screen.getByRole("button", { name: "选择关注人物与 Lab" });
  trigger.focus();
  await user.keyboard("{Enter}");
  const search = screen.getByRole("textbox", { name: "搜索人物与 Lab" });
  expect(search).toHaveFocus();
  await user.type(search, "Researcher");
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  await user.tab();
  await user.keyboard(" ");
  expect(screen.getByRole("checkbox")).toBeChecked();
  await user.keyboard("{Escape}");
  expect(
    screen.queryByRole("dialog", { name: "Focus Timeline" }),
  ).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
  expect(screen.getByText("3 条")).toBeVisible();
});

it("opens a target independently of event selection; Shift-click toggles focus", async () => {
  const user = userEvent.setup();
  const client = fixtureClient();
  const profile = vi.spyOn(client, "targetProfile");
  render(<App client={client} />);
  await screen.findByRole("heading", { name: exampleEvents[0].title });
  const target = screen.getByRole("button", {
    name: "查看 Example Researcher B 的档案",
  });
  await user.click(target);
  expect(await screen.findByRole("heading", { name: "Example Researcher B" })).toBeVisible();
  expect(profile).toHaveBeenCalledWith("demo-person-b");
  await user.click(screen.getByRole("button", { name: "返回研究文章" }));
  expect(screen.getByRole("heading", { name: exampleEvents[0].title })).toBeVisible();
  await user.keyboard("{Shift>}");
  await user.click(target);
  await user.keyboard("{/Shift}");
  await waitFor(() => expect(screen.getByText("1 条")).toBeVisible());
  await user.click(
    screen.getByRole("button", { name: exampleEvents[1].title }),
  );
  await screen.findByRole("heading", { name: exampleEvents[1].title });
  expect(screen.queryByRole("region", { name: "目标档案页面" })).not.toBeInTheDocument();
});
