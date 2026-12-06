import { useLayoutEffect, useState, useSyncExternalStore } from "react";
import { Monitor, Moon, Sun } from "lucide-react";

const system = {
  read: () => Boolean(window.matchMedia?.("(prefers-color-scheme: dark)").matches),
  subscribe: (notify: () => void) => {
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    media?.addEventListener?.("change", notify);
    return () => media?.removeEventListener?.("change", notify);
  },
};
export function Appearance() {
  const [theme, setTheme] = useState<"system" | "light" | "dark">(() => {
    try { const value = localStorage.getItem("orbisarium:appearance"); return value === "light" || value === "dark" ? value : "system"; }
    catch { return "system"; }
  });
  const dark = useSyncExternalStore(system.subscribe, system.read);
  const active = theme === "system" ? (dark ? "dark" : "light") : theme;
  useLayoutEffect(() => {
    document.documentElement.dataset.readerTheme = theme;
    try { localStorage.setItem("orbisarium:appearance", theme); } catch { /* Reading works without storage. */ }
  }, [theme]);
  return <div className="appearance-control">
    <button className="icon-button" aria-label={active === "dark" ? "Use light theme" : "Use dark theme"}
      title={active === "dark" ? "Use light theme" : "Use dark theme"} onClick={() => setTheme(active === "dark" ? "light" : "dark")}>
      {active === "dark" ? <Sun size={18}/> : <Moon size={18}/>}
    </button>
    {theme !== "system" && <button className="icon-button" aria-label="Use system theme" title="Use system theme" onClick={() => setTheme("system")}><Monitor size={16}/></button>}
  </div>;
}
