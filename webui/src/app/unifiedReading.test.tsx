import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { fixtureClient } from "../test/fixtureClient";

describe("integrated Reader", () => {
  beforeEach(() => {
    localStorage.removeItem("orbisarium:appearance");
    vi.stubGlobal("matchMedia", () => ({matches:false, addEventListener(){},removeEventListener(){}}));
    HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
  });
  afterEach(() => vi.unstubAllGlobals());
  it("provides a real local graph entry without replacing the source Reader", async () => {
    render(<App client={fixtureClient()} />);
    const heading = await screen.findByRole("heading", {name: /示例 A：Agent/});
    fireEvent.click(screen.getByRole("button", {name: "Local Graph"}));
    expect(heading).toBeVisible();
    expect(await screen.findByRole("dialog", {name: "Local Graph"})).toBeVisible();
  });
  it("has a manual appearance control independent of host appearance", async () => {
    render(<App client={fixtureClient()} />);
    await screen.findByRole("heading", {name: /示例 A：Agent/});
    fireEvent.click(screen.getByRole("button", {name: "Use dark theme"}));
    expect(document.documentElement.dataset.readerTheme).toBe("dark");
    fireEvent.click(screen.getByRole("button", {name: "Use light theme"}));
    expect(document.documentElement.dataset.readerTheme).toBe("light");
  });
});
