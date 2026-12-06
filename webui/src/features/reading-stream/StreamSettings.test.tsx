import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState, type ComponentProps } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StreamSettings from "./StreamSettings";

type Preferences = Partial<Omit<ComponentProps<typeof StreamSettings>, "opener" | "onClose">>;

function Workspace({disabled = false, ...preferences}: Preferences) {
  const opener = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  return <>
    <nav className="rs-rail"><button ref={opener} onClick={() => setOpen(v => !v)}>设置</button></nav>
    <button>阅读</button>
    {open && <StreamSettings opener={opener} theme="system" hand={disabled ? undefined : "right"} disabled={disabled}
      onTheme={() => {}} onHand={() => {}} onClose={() => setOpen(false)} {...preferences}/>}
  </>;
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = vi.fn(function (this: HTMLDialogElement) { this.setAttribute("open", ""); });
  HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) { this.removeAttribute("open"); });
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const openSettings = () => fireEvent.click(screen.getByRole("button", {name:"设置"}));

it("opens a settings workspace with its own category navigation and Appearance content", () => {
  render(<Workspace/>);
  openSettings();
  const workspace = screen.getByRole("dialog", {name:"设置"});
  const navigation = within(workspace).getByRole("navigation", {name:"设置分类"});
  expect(within(navigation).getByRole("link", {name:"外观"})).toHaveAttribute("aria-current", "page");
  expect(within(navigation).getAllByRole("link")).toHaveLength(1);
  expect(within(workspace).getByRole("region", {name:"外观"})).toContainElement(screen.getByRole("group", {name:"主题"}));
  expect(HTMLDialogElement.prototype.showModal).toHaveBeenCalledOnce();
  expect(workspace.style.left).toBe("");
  expect(screen.getByRole("button", {name:"关闭设置"})).toHaveFocus();
});

it("defaults to Medium and disables unwired size preferences", () => {
  render(<Workspace/>);
  openSettings();
  expect(screen.queryByRole("slider")).not.toBeInTheDocument();
  expect(screen.getByRole("radio", {name:"Medium"})).toBeChecked();
  for (const name of ["Small", "Medium", "Large"]) expect(screen.getByRole("radio", {name})).toBeDisabled();
});

it("emits exactly 14, 16 and 18px independently of server state", () => {
  const onFontSize = vi.fn();
  const {rerender} = render(<Workspace disabled fontSize={17} onFontSize={onFontSize}/>);
  openSettings();
  const group = screen.getByRole("group", {name:"界面大小"});
  expect(within(group).getAllByRole("radio").every(r => !(r as HTMLInputElement).checked)).toBe(true);
  expect(screen.getByText("106%")).toBeVisible();
  for (const [name, value] of [["Small", 14], ["Medium", 16], ["Large", 18]] as const) {
    const radio = screen.getByRole("radio", {name});
    expect(radio).toBeEnabled();
    fireEvent.click(radio);
    expect(onFontSize).toHaveBeenLastCalledWith(value);
    rerender(<Workspace disabled fontSize={value} onFontSize={onFontSize}/>);
    expect(radio).toBeChecked();
    expect(screen.getByText(`${Math.round(value / 16 * 100)}%`)).toBeVisible();
  }
});

it("renders visual theme previews and preserves controlled theme and direction callbacks", () => {
  const onTheme = vi.fn(), onHand = vi.fn();
  const {rerender} = render(<Workspace onTheme={onTheme} onHand={onHand}/>);
  openSettings();
  expect(screen.getByRole("radio", {name:"跟随系统"})).toBeChecked();
  expect(document.querySelectorAll(".rs-pref-preview")).toHaveLength(3);
  for (const [name, theme] of [["浅色", "light"], ["深色", "dark"], ["跟随系统", "system"]] as const) {
    fireEvent.click(screen.getByRole("radio", {name}));
    expect(onTheme).toHaveBeenLastCalledWith(theme);
    rerender(<Workspace theme={theme} onTheme={onTheme} onHand={onHand}/>);
    expect(screen.getByRole("radio", {name})).toBeChecked();
  }
  fireEvent.click(screen.getByRole("radio", {name:"Left"}));
  expect(onHand).toHaveBeenCalledWith("left");
  rerender(<Workspace hand="left" onTheme={onTheme} onHand={onHand}/>);
  fireEvent.click(screen.getByRole("radio", {name:"Right"}));
  expect(onHand).toHaveBeenLastCalledWith("right");
});

it("does not invent a direction before data arrives or close on an outside pointer", () => {
  render(<Workspace disabled/>);
  openSettings();
  expect(screen.getByRole("radio", {name:"Left"})).toBeDisabled();
  expect(screen.getByRole("radio", {name:"Right"})).not.toBeChecked();
  expect(screen.getByRole("radio", {name:"跟随系统"})).toBeEnabled();
  fireEvent.pointerDown(screen.getByRole("button", {name:"阅读"}));
  expect(screen.getByRole("dialog")).toBeInTheDocument();
});

it("supports keyboard navigation between native size radios", async () => {
  const user = userEvent.setup(), onFontSize = vi.fn();
  render(<Workspace onFontSize={onFontSize}/>);
  openSettings();
  screen.getByRole("radio", {name:"Medium"}).focus();
  await user.keyboard("{ArrowRight}");
  expect(onFontSize).toHaveBeenCalledWith(18);
  expect(screen.getByRole("radio", {name:"Large"})).toHaveFocus();
});

it.each(["Escape", "cancel", "button"])("closes via %s and restores focus", method => {
  render(<Workspace/>);
  const gear = screen.getByRole("button", {name:"设置"});
  openSettings();
  const panel = screen.getByRole("dialog");
  if (method === "Escape") fireEvent.keyDown(panel, {key:"Escape"});
  else if (method === "cancel") fireEvent(panel, new Event("cancel", {cancelable:true}));
  else fireEvent.click(screen.getByRole("button", {name:"关闭设置"}));
  expect(panel).not.toBeInTheDocument();
  expect(gear).toHaveFocus();
});

it("ignores Escape during composition and closes cleanly after reopening", () => {
  render(<Workspace/>);
  openSettings();
  fireEvent.keyDown(screen.getByRole("dialog"), {key:"Escape", isComposing:true});
  expect(screen.getByRole("dialog")).toBeVisible();
  fireEvent.keyDown(screen.getByRole("dialog"), {key:"Escape"});
  openSettings();
  expect(screen.getByRole("button", {name:"关闭设置"})).toHaveFocus();
  fireEvent.keyDown(screen.getByRole("dialog"), {key:"Escape"});
  expect(screen.getByRole("button", {name:"设置"})).toHaveFocus();
});
