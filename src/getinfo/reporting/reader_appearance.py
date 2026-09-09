from __future__ import annotations

import html
import json
from dataclasses import dataclass


APPEARANCE_STORAGE_KEY = "getinfo.reader.appearance.v1"
DEFAULT_THEME_ID = "user-default"


@dataclass(frozen=True)
class ReaderThemePreset:
    theme_id: str
    label: str
    description: str
    swatches: tuple[str, str, str]
    variables: dict[str, str]


_SYSTEM_SANS = (
    '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", '
    '"Noto Sans CJK SC", sans-serif'
)
_HUMANIST_SANS = (
    '"Avenir Next", Avenir, "Segoe UI", "PingFang SC", '
    '"Noto Sans CJK SC", sans-serif'
)
_EDITORIAL_SERIF = (
    'Charter, "Bitstream Charter", "Sitka Text", Georgia, '
    '"Songti SC", serif'
)
_CJK_SERIF = (
    '"Songti SC", "STSong", "Noto Serif CJK SC", "Source Han Serif SC", '
    'Georgia, serif'
)
_JOURNAL_SERIF = (
    'Harding, Palatino, "Palatino Linotype", "Book Antiqua", '
    '"Songti SC", serif'
)


THEME_PRESETS: tuple[ReaderThemePreset, ...] = (
    ReaderThemePreset(
        theme_id="apple",
        label="Apple",
        description="Quiet glass surfaces and compact system typography",
        swatches=("#f2f2f4", "#ffffff", "#0066cc"),
        variables={
            "--page": "#f2f2f4",
            "--surface": "rgba(255, 255, 255, 0.72)",
            "--paper": "#ffffff",
            "--ink": "#1d1d1f",
            "--muted": "#6e6e73",
            "--line": "#d8d8dc",
            "--line-strong": "#a8a8ad",
            "--accent": "#0066cc",
            "--accent-soft": "#eaf3fc",
            "--signal": "#b14f34",
            "--research": "#26745f",
            "--status": "#8a651d",
            "--code": "#1d1d1f",
            "--code-ink": "#f5f5f7",
            "--reader-font-body": _SYSTEM_SANS,
            "--reader-font-ui": _SYSTEM_SANS,
            "--reader-font-heading": _SYSTEM_SANS,
            "--reader-column": "800px",
            "--reader-font-size": "17px",
            "--reader-line-height": "1.68",
            "--reader-paragraph-space": "19px",
            "--reader-section-space": "68px",
            "--reader-heading-weight": "650",
            "--reader-corner": "10px",
            "--reader-rule-color": "#0066cc",
            "--reader-rule-width": "1px",
            "--reader-title-size": "44px",
            "--reader-section-title-size": "26px",
            "--reader-event-title-size": "28px",
            "--source-reading-bg": "rgba(255, 255, 255, 0.76)",
            "--source-reading-border": "rgba(60, 60, 67, 0.18)",
            "--source-reading-radius": "12px",
            "--source-reading-shadow": "0 12px 38px rgba(0, 0, 0, 0.07)",
            "--source-reading-summary-padding": "17px 18px",
            "--source-reading-content-padding": "6px 20px 24px 54px",
            "--source-reading-marker-size": "24px",
        },
    ),
    ReaderThemePreset(
        theme_id="claude",
        label="Claude",
        description="Warm, spacious, quietly editorial",
        swatches=("#eee9df", "#faf9f5", "#d97757"),
        variables={
            "--page": "#eee9df",
            "--surface": "#f5f1e9",
            "--paper": "#faf9f5",
            "--ink": "#201f1b",
            "--muted": "#6f6a61",
            "--line": "#ded7ca",
            "--line-strong": "#aaa092",
            "--accent": "#c96442",
            "--accent-soft": "#f5e5dc",
            "--signal": "#c96442",
            "--research": "#3f7064",
            "--status": "#82692d",
            "--code": "#28241f",
            "--code-ink": "#f7f2e9",
            "--reader-font-body": _HUMANIST_SANS,
            "--reader-font-ui": _SYSTEM_SANS,
            "--reader-font-heading": _EDITORIAL_SERIF,
            "--reader-column": "740px",
            "--reader-font-size": "18px",
            "--reader-line-height": "1.75",
            "--reader-paragraph-space": "21px",
            "--reader-section-space": "72px",
            "--reader-heading-weight": "600",
            "--reader-corner": "6px",
            "--reader-rule-color": "#c96442",
            "--reader-rule-width": "1px",
            "--reader-title-size": "44px",
            "--reader-section-title-size": "26px",
            "--reader-event-title-size": "28px",
            "--source-reading-bg": "#faf8f3",
            "--source-reading-border": "#d8cfc0",
            "--source-reading-radius": "6px",
            "--source-reading-shadow": "0 12px 32px rgba(65, 50, 38, 0.07)",
            "--source-reading-summary-padding": "21px 22px",
            "--source-reading-content-padding": "3px 22px 26px 58px",
            "--source-reading-marker-size": "25px",
        },
    ),
    ReaderThemePreset(
        theme_id="deepmind",
        label="DeepMind",
        description="Technical clarity with a strong research signal",
        swatches=("#f2f5f6", "#ffffff", "#0b57d0"),
        variables={
            "--page": "#f2f5f6",
            "--surface": "#f8fafb",
            "--paper": "#ffffff",
            "--ink": "#15202b",
            "--muted": "#5f6c76",
            "--line": "#d5e0e5",
            "--line-strong": "#9eb2bd",
            "--accent": "#0b57d0",
            "--accent-soft": "#e8f0fe",
            "--signal": "#a84b34",
            "--research": "#176d5b",
            "--status": "#80611d",
            "--code": "#17212b",
            "--code-ink": "#f4f7f9",
            "--reader-font-body": _SYSTEM_SANS,
            "--reader-font-ui": _SYSTEM_SANS,
            "--reader-font-heading": _SYSTEM_SANS,
            "--reader-column": "820px",
            "--reader-font-size": "17px",
            "--reader-line-height": "1.72",
            "--reader-paragraph-space": "20px",
            "--reader-section-space": "70px",
            "--reader-heading-weight": "650",
            "--reader-corner": "4px",
            "--reader-rule-color": "#0b57d0",
            "--reader-rule-width": "2px",
            "--reader-title-size": "45px",
            "--reader-section-title-size": "26px",
            "--reader-event-title-size": "29px",
            "--source-reading-bg": "#ffffff",
            "--source-reading-border": "#cad9e0",
            "--source-reading-radius": "4px",
            "--source-reading-shadow": "none",
            "--source-reading-summary-padding": "19px 20px 19px 23px",
            "--source-reading-content-padding": "5px 24px 28px 60px",
            "--source-reading-marker-size": "26px",
        },
    ),
    ReaderThemePreset(
        theme_id="openai",
        label="OpenAI",
        description="Restrained, high-contrast editorial clarity",
        swatches=("#f2f2ee", "#ffffff", "#111111"),
        variables={
            "--page": "#f2f2ee",
            "--surface": "#f8f8f5",
            "--paper": "#ffffff",
            "--ink": "#111111",
            "--muted": "#61615b",
            "--line": "#d8d8d1",
            "--line-strong": "#9d9d96",
            "--accent": "#111111",
            "--accent-soft": "#ebebe6",
            "--signal": "#a64f38",
            "--research": "#176b56",
            "--status": "#80601c",
            "--code": "#171717",
            "--code-ink": "#f4f4f0",
            "--reader-font-body": _SYSTEM_SANS,
            "--reader-font-ui": _SYSTEM_SANS,
            "--reader-font-heading": _SYSTEM_SANS,
            "--reader-column": "820px",
            "--reader-font-size": "17px",
            "--reader-line-height": "1.68",
            "--reader-paragraph-space": "20px",
            "--reader-section-space": "70px",
            "--reader-heading-weight": "620",
            "--reader-corner": "4px",
            "--reader-rule-color": "#111111",
            "--reader-rule-width": "1px",
            "--reader-title-size": "46px",
            "--reader-section-title-size": "26px",
            "--reader-event-title-size": "29px",
            "--source-reading-bg": "#ffffff",
            "--source-reading-border": "#111111",
            "--source-reading-radius": "0px",
            "--source-reading-shadow": "none",
            "--source-reading-summary-padding": "19px 18px",
            "--source-reading-content-padding": "6px 22px 26px 57px",
            "--source-reading-marker-size": "24px",
        },
    ),
    ReaderThemePreset(
        theme_id="notion",
        label="Notion",
        description="Rhythmic paragraphs with compact lists",
        swatches=("#f7f7f5", "#ffffff", "#37352f"),
        variables={
            "--page": "#f7f7f5",
            "--surface": "#ffffff",
            "--paper": "#ffffff",
            "--ink": "#37352f",
            "--muted": "#787774",
            "--line": "#e4e2df",
            "--line-strong": "#aaa7a1",
            "--accent": "#2f6fbe",
            "--accent-soft": "#eef4fb",
            "--signal": "#a34f35",
            "--research": "#28715d",
            "--status": "#8a6724",
            "--code": "#252421",
            "--code-ink": "#f6f5f2",
            "--reader-font-body": _EDITORIAL_SERIF,
            "--reader-font-ui": _SYSTEM_SANS,
            "--reader-font-heading": _SYSTEM_SANS,
            "--reader-column": "700px",
            "--reader-font-size": "20px",
            "--reader-line-height": "1.55",
            "--reader-paragraph-space": "13px",
            "--reader-section-space": "58px",
            "--reader-heading-weight": "700",
            "--reader-corner": "4px",
            "--reader-rule-color": "#37352f",
            "--reader-rule-width": "1px",
            "--reader-title-size": "44px",
            "--reader-section-title-size": "25px",
            "--reader-event-title-size": "27px",
            "--source-reading-bg": "transparent",
            "--source-reading-border": "transparent",
            "--source-reading-radius": "3px",
            "--source-reading-shadow": "none",
            "--source-reading-summary-padding": "8px 7px",
            "--source-reading-content-padding": "7px 8px 20px 32px",
            "--source-reading-marker-size": "19px",
        },
    ),
    ReaderThemePreset(
        theme_id="readwise",
        label="Readwise",
        description="Warm, focused power-reader mode",
        swatches=("#edf0ed", "#fbfcf7", "#c45a2c"),
        variables={
            "--page": "#edf0ed",
            "--surface": "#f6f8f3",
            "--paper": "#fbfcf7",
            "--ink": "#292820",
            "--muted": "#6f7068",
            "--line": "#d9ddd3",
            "--line-strong": "#a3aa9d",
            "--accent": "#c45a2c",
            "--accent-soft": "#f6e9df",
            "--signal": "#a44b2c",
            "--research": "#2f735c",
            "--status": "#8b681d",
            "--code": "#252821",
            "--code-ink": "#f3f5ed",
            "--reader-font-body": _EDITORIAL_SERIF,
            "--reader-font-ui": _HUMANIST_SANS,
            "--reader-font-heading": _EDITORIAL_SERIF,
            "--reader-column": "700px",
            "--reader-font-size": "20px",
            "--reader-line-height": "1.62",
            "--reader-paragraph-space": "22px",
            "--reader-section-space": "68px",
            "--reader-heading-weight": "650",
            "--reader-corner": "6px",
            "--reader-rule-color": "#c45a2c",
            "--reader-rule-width": "1px",
            "--reader-title-size": "44px",
            "--reader-section-title-size": "25px",
            "--reader-event-title-size": "28px",
        },
    ),
    ReaderThemePreset(
        theme_id="nature",
        label="Nature",
        description="Scientific-journal hierarchy and serif text",
        swatches=("#f3f3f1", "#ffffff", "#c53b37"),
        variables={
            "--page": "#f3f3f1",
            "--surface": "#fafafa",
            "--paper": "#ffffff",
            "--ink": "#222222",
            "--muted": "#666666",
            "--line": "#d8d8d8",
            "--line-strong": "#999999",
            "--accent": "#c53b37",
            "--accent-soft": "#f8e9e7",
            "--signal": "#c53b37",
            "--research": "#25705d",
            "--status": "#82631e",
            "--code": "#202020",
            "--code-ink": "#f5f5f5",
            "--reader-font-body": _JOURNAL_SERIF,
            "--reader-font-ui": _SYSTEM_SANS,
            "--reader-font-heading": _JOURNAL_SERIF,
            "--reader-column": "752px",
            "--reader-font-size": "18px",
            "--reader-line-height": "1.8",
            "--reader-paragraph-space": "24px",
            "--reader-section-space": "64px",
            "--reader-heading-weight": "700",
            "--reader-corner": "0px",
            "--reader-rule-color": "#c53b37",
            "--reader-rule-width": "2px",
            "--reader-title-size": "42px",
            "--reader-section-title-size": "25px",
            "--reader-event-title-size": "27px",
        },
    ),
)


THEME_IDS = (DEFAULT_THEME_ID, *(theme.theme_id for theme in THEME_PRESETS), "custom")
PRIMARY_THEME_IDS = (
    DEFAULT_THEME_ID,
    "claude",
    "readwise",
)
OVERFLOW_THEME_IDS = ("apple", "deepmind", "notion", "openai", "nature", "custom")
_THEME_BY_ID = {theme.theme_id: theme for theme in THEME_PRESETS}

FONT_STACKS = {
    "system": _SYSTEM_SANS,
    "humanist-sans": _HUMANIST_SANS,
    "editorial-serif": _EDITORIAL_SERIF,
    "cjk-serif": _CJK_SERIF,
    "mono": 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
}

CUSTOM_DEFAULTS = {
    "font": "system",
    "width": 790,
    "fontSize": 16,
    "lineHeight": 1.72,
    "paragraphSpace": 18,
    "page": "#f3f5f3",
    "paper": "#ffffff",
    "ink": "#1b211f",
    "accent": "#1768d2",
}


def render_reader_appearance_bootstrap() -> str:
    template = """  <script>
    (() => {
      const storageKey = __STORAGE_KEY__;
      const allowedThemes = new Set(__THEME_IDS__);
      const fontStacks = __FONT_STACKS__;
      const defaults = __CUSTOM_DEFAULTS__;
      const root = document.documentElement;
      const customColorScheme = (hex) => {
        const channels = [1, 3, 5].map((index) => parseInt(hex.slice(index, index + 2), 16) / 255);
        const linear = channels.map((value) => value <= 0.04045
          ? value / 12.92
          : ((value + 0.055) / 1.055) ** 2.4);
        return (0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]) < 0.36
          ? "dark"
          : "light";
      };
      try {
        const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
        const migratedTheme = saved?.theme === "tao" ? "claude" : saved?.theme;
        const theme = allowedThemes.has(migratedTheme) ? migratedTheme : "user-default";
        document.documentElement.dataset.readerTheme = theme;
        if (theme !== "custom") return;
        const custom = { ...defaults, ...(saved?.custom || {}) };
        const font = fontStacks[custom.font] || fontStacks.system;
        root.style.setProperty("--reader-font-body", font);
        root.style.setProperty("--reader-font-heading", font);
        root.style.setProperty("--reader-column", `${custom.width}px`);
        root.style.setProperty("--reader-font-size", `${custom.fontSize}px`);
        root.style.setProperty("--reader-line-height", String(custom.lineHeight));
        root.style.setProperty("--reader-paragraph-space", `${custom.paragraphSpace}px`);
        for (const name of ["page", "paper", "ink", "accent"]) {
          if (/^#[0-9a-f]{6}$/i.test(custom[name])) {
            root.style.setProperty(`--${name}`, custom[name]);
          }
        }
        root.style.colorScheme = customColorScheme(custom.paper);
      } catch (_error) {
        document.documentElement.dataset.readerTheme = "user-default";
      }
    })();
  </script>
"""
    return (
        template.replace("__STORAGE_KEY__", json.dumps(APPEARANCE_STORAGE_KEY))
        .replace("__THEME_IDS__", json.dumps(THEME_IDS))
        .replace("__FONT_STACKS__", json.dumps(FONT_STACKS))
        .replace("__CUSTOM_DEFAULTS__", json.dumps(CUSTOM_DEFAULTS))
    )


def _render_theme_selector(theme: ReaderThemePreset) -> str:
    declarations = "\n".join(
        f"  {name}: {value};" for name, value in theme.variables.items()
    )
    return (
        f'html[data-reader-theme="{theme.theme_id}"] {{\n'
        "  color-scheme: light;\n"
        f"{declarations}\n"
        "}"
    )


def render_reader_appearance_css() -> str:
    theme_css = "\n".join(_render_theme_selector(theme) for theme in THEME_PRESETS)
    custom_css = f"""
html[data-reader-theme="custom"] {{
  color-scheme: light;
  --page: {CUSTOM_DEFAULTS['page']};
  --paper: {CUSTOM_DEFAULTS['paper']};
  --ink: {CUSTOM_DEFAULTS['ink']};
  --accent: {CUSTOM_DEFAULTS['accent']};
  --surface: color-mix(in srgb, var(--paper) 94%, var(--page));
  --muted: color-mix(in srgb, var(--ink) 64%, var(--paper));
  --line: color-mix(in srgb, var(--ink) 16%, var(--paper));
  --line-strong: color-mix(in srgb, var(--ink) 34%, var(--paper));
  --accent-soft: color-mix(in srgb, var(--accent) 12%, var(--paper));
  --code: var(--ink);
  --code-ink: var(--paper);
  --reader-rule-color: var(--accent);
}}
"""
    controls_css = """
    .reader-actions {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
      max-width: min(860px, 72vw);
    }
    .reader-product {
      max-width: 34vw;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .reader-appearance-shell {
      position: relative;
      display: inline-flex;
      align-items: center;
      flex: 0 0 auto;
      font-family: var(--reader-font-ui);
    }
    .reader-appearance-toggle,
    .reader-appearance-close {
      width: 34px;
      height: 34px;
      flex: 0 0 34px;
      display: inline-grid;
      place-items: center;
      padding: 0;
      border: 1px solid var(--line);
      border-radius: 5px;
      background: color-mix(in srgb, var(--paper) 90%, transparent);
      color: var(--ink);
      font-family: var(--reader-font-ui);
      font-size: 12px;
      font-weight: 760;
      line-height: 1;
      cursor: pointer;
      transition: color 160ms ease, border-color 160ms ease, background-color 160ms ease;
    }
    .reader-appearance-toggle[data-active="true"] { color: var(--accent); }
    .reader-appearance-toggle:hover,
    .reader-appearance-close:hover {
      border-color: var(--line-strong);
      background: var(--accent-soft);
    }
    .reader-primary-theme-popover {
      --theme-indicator-x: 0px;
      --theme-indicator-width: 0px;
      position: absolute;
      z-index: 32;
      top: calc(100% + 10px);
      right: 0;
      width: max-content;
      max-width: calc(100vw - 24px);
      display: flex;
      align-items: center;
      padding: 3px;
      border: 1px solid var(--line);
      border-radius: 7px;
      background: color-mix(in srgb, var(--paper) 96%, transparent);
      box-shadow: 0 14px 40px color-mix(in srgb, var(--ink) 16%, transparent);
      opacity: 0;
      pointer-events: none;
      transform: translateY(-6px) scale(0.985);
      transform-origin: top right;
      transition: opacity 190ms ease, transform 190ms cubic-bezier(.2, .8, .2, 1);
    }
    .reader-primary-theme-popover[hidden] { display: none; }
    .reader-primary-theme-popover[data-open="true"] {
      opacity: 1;
      pointer-events: auto;
      transform: translateY(0) scale(1);
    }
    .reader-primary-theme-track {
      position: relative;
      display: flex;
      align-items: center;
      min-width: 0;
    }
    .reader-primary-theme-indicator {
      position: absolute;
      z-index: 0;
      top: 0;
      bottom: 0;
      left: 0;
      width: var(--theme-indicator-width);
      border-radius: 4px;
      background: var(--accent-soft);
      opacity: 0;
      transform: translateX(var(--theme-indicator-x));
      transition: width 190ms cubic-bezier(.2, .8, .2, 1),
        transform 190ms cubic-bezier(.2, .8, .2, 1), opacity 120ms ease;
    }
    .reader-primary-theme-track[data-has-selection="true"]
      .reader-primary-theme-indicator { opacity: 1; }
    .reader-primary-theme {
      position: relative;
      z-index: 1;
      flex: 0 0 auto;
      min-width: 0;
      height: 34px;
      padding: 0 13px;
      border: 0;
      background: transparent;
      color: var(--muted);
      font: inherit;
      font-size: 11px;
      font-weight: 650;
      line-height: 1;
      cursor: pointer;
      transition: color 150ms ease;
    }
    .reader-primary-theme:hover { color: var(--ink); }
    .reader-primary-theme[aria-checked="true"] {
      color: var(--ink);
    }
    .reader-appearance-more {
      width: 34px;
      height: 34px;
      flex: 0 0 34px;
      display: inline-grid;
      place-items: center;
      padding: 0;
      border: 0;
      border-left: 1px solid var(--line);
      border-radius: 0;
      background: transparent;
      color: var(--muted);
      font-family: var(--reader-font-ui);
      font-size: 16px;
      font-weight: 700;
      line-height: 1;
      cursor: pointer;
    }
    .reader-appearance-more:hover,
    .reader-appearance-more[data-active="true"] {
      color: var(--accent);
      background: var(--accent-soft);
    }
    .reader-appearance-toggle:focus-visible,
    .reader-appearance-close:focus-visible,
    .reader-appearance-more:focus-visible,
    .reader-primary-theme:focus-visible,
    .reader-theme-option:focus-visible,
    .reader-custom-field input:focus-visible,
    .reader-custom-field select:focus-visible,
    .reader-appearance-reset:focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }
    .reader-appearance-panel {
      position: fixed;
      z-index: 30;
      top: 62px;
      right: 12px;
      width: min(360px, calc(100vw - 24px));
      max-height: calc(100vh - 76px);
      overflow: auto;
      padding: 16px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--paper);
      color: var(--ink);
      box-shadow: 0 18px 48px color-mix(in srgb, var(--ink) 18%, transparent);
      font-family: var(--reader-font-ui);
      font-size: 14px;
      line-height: 1.4;
    }
    .reader-appearance-panel[hidden] { display: none; }
    .reader-appearance-header {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 14px;
    }
    .reader-appearance-title {
      margin: 0;
      font-size: 16px;
      line-height: 1.25;
    }
    .reader-appearance-note {
      margin: 4px 0 0;
      color: var(--muted);
      font-size: 12px;
    }
    .reader-theme-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
    }
    .reader-theme-option {
      min-width: 0;
      min-height: 86px;
      display: flex;
      flex-direction: column;
      align-items: flex-start;
      gap: 9px;
      padding: 10px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: var(--surface);
      color: var(--ink);
      text-align: left;
      cursor: pointer;
    }
    .reader-theme-option:hover { border-color: var(--line-strong); }
    .reader-theme-option[aria-checked="true"] {
      border-color: var(--accent);
      background: var(--accent-soft);
      box-shadow: inset 0 0 0 1px var(--accent);
    }
    .reader-theme-swatches {
      width: 100%;
      height: 18px;
      display: grid;
      grid-template-columns: 1.35fr 1fr 0.55fr;
      overflow: hidden;
      border: 1px solid color-mix(in srgb, var(--line-strong) 55%, transparent);
      border-radius: 3px;
    }
    .reader-theme-swatches i { display: block; }
    .reader-theme-option strong {
      display: block;
      font-size: 13px;
      line-height: 1.2;
    }
    .reader-theme-option small {
      display: block;
      margin-top: 3px;
      color: var(--muted);
      font-size: 10px;
      line-height: 1.3;
    }
    .reader-custom-controls {
      margin-top: 16px;
      padding-top: 16px;
      border-top: 1px solid var(--line);
    }
    .reader-custom-controls[hidden] { display: none; }
    .reader-custom-heading {
      margin: 0 0 12px;
      font-size: 13px;
    }
    .reader-custom-field {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      align-items: center;
      gap: 8px 12px;
      margin: 12px 0;
    }
    .reader-custom-field > label { font-size: 12px; font-weight: 650; }
    .reader-custom-field > output {
      color: var(--muted);
      font-size: 11px;
      font-variant-numeric: tabular-nums;
    }
    .reader-custom-field input[type="range"],
    .reader-custom-field select {
      grid-column: 1 / -1;
      width: 100%;
    }
    .reader-custom-field select {
      min-height: 34px;
      padding: 5px 8px;
      border: 1px solid var(--line);
      border-radius: 4px;
      background: var(--paper);
      color: var(--ink);
      font: inherit;
    }
    .reader-color-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 8px;
      margin-top: 14px;
    }
    .reader-color-field {
      display: grid;
      gap: 5px;
      color: var(--muted);
      font-size: 10px;
      text-align: center;
    }
    .reader-color-field input {
      width: 100%;
      min-width: 0;
      height: 30px;
      padding: 2px;
      border: 1px solid var(--line);
      border-radius: 4px;
      background: var(--paper);
      cursor: pointer;
    }
    .reader-appearance-footer {
      display: flex;
      justify-content: flex-end;
      margin-top: 16px;
      padding-top: 12px;
      border-top: 1px solid var(--line);
    }
    .reader-appearance-reset {
      padding: 7px 9px;
      border: 0;
      background: transparent;
      color: var(--muted);
      font: inherit;
      cursor: pointer;
    }
    .reader-appearance-reset:hover { color: var(--accent); }
    @media (max-width: 520px) {
      .reader-product { display: none; }
      .reader-actions { width: auto; max-width: none; }
      .reader-primary-theme { padding-inline: 11px; }
      .reader-theme-grid { grid-template-columns: 1fr; }
      .reader-theme-option { min-height: 68px; }
    }
    @media (prefers-reduced-motion: reduce) {
      .reader-primary-theme-popover,
      .reader-primary-theme-indicator,
      .reader-appearance-toggle,
      .reader-appearance-close { transition: none; }
    }
"""
    return f"{theme_css}\n{custom_css}\n{controls_css}"


def _render_theme_option(
    theme_id: str,
    label: str,
    description: str,
    swatches: tuple[str, str, str],
) -> str:
    swatch_html = "".join(
        f'<i style="background:{html.escape(color, quote=True)}"></i>'
        for color in swatches
    )
    checked = "true" if theme_id == DEFAULT_THEME_ID else "false"
    return (
        '<button type="button" class="reader-theme-option" role="radio" '
        f'aria-checked="{checked}" data-reader-theme-option="{theme_id}">'
        f'<span class="reader-theme-swatches" aria-hidden="true">{swatch_html}</span>'
        f"<span><strong>{html.escape(label)}</strong>"
        f"<small>{html.escape(description)}</small></span></button>"
    )


def render_reader_appearance_trigger() -> str:
    labels = {
        DEFAULT_THEME_ID: "Default",
        "claude": "Essay",
        "readwise": "Focus",
    }
    options = "".join(
        '<button type="button" class="reader-primary-theme" role="radio" '
        f'aria-checked="{str(theme_id == DEFAULT_THEME_ID).lower()}" '
        f'data-reader-primary-theme="{theme_id}" title="{labels[theme_id]}">'
        f'{labels[theme_id]}</button>'
        for theme_id in PRIMARY_THEME_IDS
    )
    return f"""<div class="reader-appearance-shell">
      <button type="button" class="reader-appearance-toggle"
        id="reader-appearance-trigger" data-reader-appearance-toggle
        aria-controls="reader-primary-theme-popover" aria-expanded="false"
        aria-label="Reading appearance" title="Reading appearance">
        <span aria-hidden="true">Aa</span>
      </button>
      <div class="reader-primary-theme-popover" id="reader-primary-theme-popover" hidden>
        <div class="reader-primary-theme-track" role="radiogroup"
          aria-label="Quick reading styles">
          <span class="reader-primary-theme-indicator" aria-hidden="true"></span>
          {options}
        </div>
        <button type="button" class="reader-appearance-more"
          data-reader-appearance-more aria-controls="reader-appearance-panel"
          aria-expanded="false" aria-label="More reading styles"
          title="More reading styles"><span aria-hidden="true">&hellip;</span></button>
      </div>
    </div>"""


def render_reader_appearance_panel() -> str:
    options = [
        _render_theme_option(
            _THEME_BY_ID[theme_id].theme_id,
            _THEME_BY_ID[theme_id].label,
            _THEME_BY_ID[theme_id].description,
            _THEME_BY_ID[theme_id].swatches,
        )
        for theme_id in OVERFLOW_THEME_IDS
        if theme_id != "custom"
    ]
    options.append(
        _render_theme_option(
            "custom",
            "Custom",
            "Your saved typography and colors",
            ("#e8edf2", "#ffffff", "#5d63d8"),
        )
    )
    theme_options = "".join(options)
    return f"""<aside class="reader-appearance-panel" id="reader-appearance-panel"
    role="dialog" aria-label="Reader appearance" hidden>
    <div class="reader-appearance-header">
      <div>
        <h2 class="reader-appearance-title">More reading styles</h2>
        <p class="reader-appearance-note">Display only. Research content is unchanged.</p>
      </div>
      <button type="button" class="reader-appearance-close"
        data-reader-appearance-close aria-label="Close appearance panel"
        title="Close"><span aria-hidden="true">&times;</span></button>
    </div>
    <div class="reader-theme-grid" role="radiogroup" aria-label="More reading styles">
      {theme_options}
    </div>
    <section class="reader-custom-controls" data-reader-custom-controls hidden>
      <h3 class="reader-custom-heading">Custom settings</h3>
      <div class="reader-custom-field">
        <label for="reader-custom-font">Typeface</label>
        <select id="reader-custom-font" data-reader-custom="font">
          <option value="system">System Sans</option>
          <option value="humanist-sans">Humanist Sans</option>
          <option value="editorial-serif">Editorial Serif</option>
          <option value="cjk-serif">CJK Serif</option>
          <option value="mono">Mono</option>
        </select>
      </div>
      <div class="reader-custom-field">
        <label for="reader-custom-width">Column width</label>
        <output id="reader-custom-width-value" for="reader-custom-width">790 px</output>
        <input id="reader-custom-width" data-reader-custom="width" type="range"
          min="620" max="920" step="10" value="790">
      </div>
      <div class="reader-custom-field">
        <label for="reader-custom-font-size">Text size</label>
        <output id="reader-custom-font-size-value" for="reader-custom-font-size">16 px</output>
        <input id="reader-custom-font-size" data-reader-custom="fontSize" type="range"
          min="14" max="24" step="1" value="16">
      </div>
      <div class="reader-custom-field">
        <label for="reader-custom-line-height">Line height</label>
        <output id="reader-custom-line-height-value" for="reader-custom-line-height">1.72</output>
        <input id="reader-custom-line-height" data-reader-custom="lineHeight" type="range"
          min="1.4" max="2" step="0.05" value="1.72">
      </div>
      <div class="reader-custom-field">
        <label for="reader-custom-paragraph-space">Paragraph spacing</label>
        <output id="reader-custom-paragraph-space-value"
          for="reader-custom-paragraph-space">18 px</output>
        <input id="reader-custom-paragraph-space" data-reader-custom="paragraphSpace"
          type="range" min="10" max="28" step="1" value="18">
      </div>
      <div class="reader-color-grid" aria-label="Custom colors">
        <label class="reader-color-field" for="reader-custom-page">Page
          <input id="reader-custom-page" data-reader-custom="page" type="color" value="#f3f5f3">
        </label>
        <label class="reader-color-field" for="reader-custom-paper">Paper
          <input id="reader-custom-paper" data-reader-custom="paper" type="color" value="#ffffff">
        </label>
        <label class="reader-color-field" for="reader-custom-ink">Text
          <input id="reader-custom-ink" data-reader-custom="ink" type="color" value="#1b211f">
        </label>
        <label class="reader-color-field" for="reader-custom-accent">Accent
          <input id="reader-custom-accent" data-reader-custom="accent" type="color" value="#1768d2">
        </label>
      </div>
    </section>
    <div class="reader-appearance-footer">
      <button type="button" class="reader-appearance-reset"
        data-reader-appearance-reset>Reset appearance</button>
    </div>
  </aside>"""


def render_reader_appearance_script() -> str:
    template = """    (() => {
      const storageKey = __STORAGE_KEY__;
      const allowedThemes = new Set(__THEME_IDS__);
      const fontStacks = __FONT_STACKS__;
      const defaults = __CUSTOM_DEFAULTS__;
      const customProperties = [
        "--reader-font-body", "--reader-font-heading", "--reader-column",
        "--reader-font-size", "--reader-line-height", "--reader-paragraph-space",
        "--page", "--surface", "--paper", "--ink", "--accent", "color-scheme"
      ];
      const ranges = {
        width: [620, 920], fontSize: [14, 24],
        lineHeight: [1.4, 2], paragraphSpace: [10, 28]
      };
      const root = document.documentElement;
      const appearanceToggle = document.getElementById("reader-appearance-trigger");
      const quickPopover = document.getElementById("reader-primary-theme-popover");
      const quickTrack = quickPopover?.querySelector(".reader-primary-theme-track");
      const moreButton = quickPopover?.querySelector("[data-reader-appearance-more]");
      const panel = document.getElementById("reader-appearance-panel");
      const closeButton = panel?.querySelector("[data-reader-appearance-close]");
      const resetButton = panel?.querySelector("[data-reader-appearance-reset]");
      const customPanel = panel?.querySelector("[data-reader-custom-controls]");
      const primaryOptions = [...document.querySelectorAll("[data-reader-primary-theme]")];
      const themeOptions = [...(panel?.querySelectorAll("[data-reader-theme-option]") || [])];
      const customInputs = [...(panel?.querySelectorAll("[data-reader-custom]") || [])];
      const colorPattern = /^#[0-9a-f]{6}$/i;
      let quickCloseTimer = null;

      const clamp = (value, lower, upper) => Math.min(upper, Math.max(lower, value));
      const customColorScheme = (hex) => {
        const channels = [1, 3, 5].map((index) => parseInt(hex.slice(index, index + 2), 16) / 255);
        const linear = channels.map((value) => value <= 0.04045
          ? value / 12.92
          : ((value + 0.055) / 1.055) ** 2.4);
        return (0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]) < 0.36
          ? "dark"
          : "light";
      };
      const loadState = () => {
        try {
          const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
          const migratedTheme = saved?.theme === "tao" ? "claude" : saved?.theme;
          return {
            theme: allowedThemes.has(migratedTheme) ? migratedTheme : "user-default",
            custom: { ...defaults, ...(saved?.custom || {}) }
          };
        } catch (_error) {
          return { theme: "user-default", custom: { ...defaults } };
        }
      };
      let state = loadState();

      const normalizeCustom = (custom) => {
        const next = { ...defaults, ...custom };
        next.font = fontStacks[next.font] ? next.font : defaults.font;
        for (const [name, bounds] of Object.entries(ranges)) {
          const numeric = Number(next[name]);
          next[name] = clamp(Number.isFinite(numeric) ? numeric : defaults[name], ...bounds);
        }
        for (const name of ["page", "paper", "ink", "accent"]) {
          if (!colorPattern.test(next[name])) next[name] = defaults[name];
        }
        return next;
      };
      state.custom = normalizeCustom(state.custom);

      const saveState = () => {
        try {
          localStorage.setItem(storageKey, JSON.stringify(state));
        } catch (_error) {
          // A standalone file may run where persistent storage is unavailable.
        }
      };
      const clearCustomProperties = () => {
        for (const property of customProperties) root.style.removeProperty(property);
      };
      const applyCustomProperties = (custom) => {
        clearCustomProperties();
        const font = fontStacks[custom.font];
        root.style.setProperty("--reader-font-body", font);
        root.style.setProperty("--reader-font-heading", font);
        root.style.setProperty("--reader-column", `${custom.width}px`);
        root.style.setProperty("--reader-font-size", `${custom.fontSize}px`);
        root.style.setProperty("--reader-line-height", String(custom.lineHeight));
        root.style.setProperty("--reader-paragraph-space", `${custom.paragraphSpace}px`);
        root.style.setProperty("--page", custom.page);
        root.style.setProperty("--paper", custom.paper);
        root.style.setProperty("--ink", custom.ink);
        root.style.setProperty("--accent", custom.accent);
        root.style.colorScheme = customColorScheme(custom.paper);
      };
      const updateControls = () => {
        for (const option of primaryOptions) {
          option.setAttribute(
            "aria-checked",
            String(option.dataset.readerPrimaryTheme === state.theme)
          );
        }
        for (const option of themeOptions) {
          option.setAttribute(
            "aria-checked",
            String(option.dataset.readerThemeOption === state.theme)
          );
        }
        if (appearanceToggle) appearanceToggle.dataset.active = String(state.theme !== "user-default");
        if (moreButton) {
          moreButton.dataset.active = String(
            themeOptions.some((option) => option.dataset.readerThemeOption === state.theme)
          );
        }
        if (customPanel) customPanel.hidden = state.theme !== "custom";
        for (const input of customInputs) {
          const name = input.dataset.readerCustom;
          input.value = String(state.custom[name]);
          const output = document.getElementById(`${input.id}-value`);
          if (!output) continue;
          const suffix = ["width", "fontSize", "paragraphSpace"].includes(name) ? " px" : "";
          output.value = `${state.custom[name]}${suffix}`;
          output.textContent = output.value;
        }
      };
      const moveQuickIndicator = () => {
        if (!quickTrack) return;
        const selected = primaryOptions.find(
          (option) => option.getAttribute("aria-checked") === "true"
        );
        quickTrack.dataset.hasSelection = String(Boolean(selected));
        if (!selected) return;
        quickTrack.style.setProperty("--theme-indicator-x", `${selected.offsetLeft}px`);
        quickTrack.style.setProperty("--theme-indicator-width", `${selected.offsetWidth}px`);
      };
      const applyState = ({ persist = true } = {}) => {
        root.dataset.readerTheme = state.theme;
        if (state.theme === "custom") applyCustomProperties(state.custom);
        else clearCustomProperties();
        updateControls();
        if (quickPopover?.hidden === false) requestAnimationFrame(moveQuickIndicator);
        if (persist) saveState();
      };
      const setPanelOpen = (open, returnFocus = false) => {
        if (!panel) return;
        panel.hidden = !open;
        moreButton?.setAttribute("aria-expanded", String(open));
        if (open) {
          panel.querySelector('[aria-checked="true"]')?.focus();
        } else if (returnFocus) {
          appearanceToggle?.focus();
        }
      };
      const setQuickOpen = (open, returnFocus = false) => {
        if (!appearanceToggle || !quickPopover) return;
        if (quickCloseTimer) {
          clearTimeout(quickCloseTimer);
          quickCloseTimer = null;
        }
        appearanceToggle.setAttribute("aria-expanded", String(open));
        if (open) {
          setPanelOpen(false);
          quickPopover.hidden = false;
          requestAnimationFrame(() => {
            quickPopover.dataset.open = "true";
            moveQuickIndicator();
            primaryOptions.find(
              (option) => option.getAttribute("aria-checked") === "true"
            )?.focus();
          });
          return;
        }
        quickPopover.dataset.open = "false";
        quickCloseTimer = setTimeout(() => {
          if (quickPopover.dataset.open !== "true") quickPopover.hidden = true;
          quickCloseTimer = null;
        }, 200);
        if (returnFocus) appearanceToggle.focus();
      };

      appearanceToggle?.addEventListener("click", () => {
        setQuickOpen(quickPopover?.hidden !== false || quickPopover?.dataset.open !== "true");
      });
      moreButton?.addEventListener("click", () => {
        setQuickOpen(false);
        setPanelOpen(true);
      });
      closeButton?.addEventListener("click", () => setPanelOpen(false, true));
      for (const option of primaryOptions) {
        option.addEventListener("click", () => {
          state.theme = option.dataset.readerPrimaryTheme;
          applyState();
        });
        option.addEventListener("keydown", (event) => {
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          const current = primaryOptions.indexOf(option);
          const next = event.key === "Home"
            ? 0
            : event.key === "End"
              ? primaryOptions.length - 1
              : (current + (event.key === "ArrowRight" ? 1 : -1) + primaryOptions.length)
                % primaryOptions.length;
          primaryOptions[next].focus();
          primaryOptions[next].click();
        });
      }
      for (const option of themeOptions) {
        option.addEventListener("click", () => {
          state.theme = option.dataset.readerThemeOption;
          applyState();
        });
      }
      for (const input of customInputs) {
        const eventName = input.tagName === "SELECT" ? "change" : "input";
        input.addEventListener(eventName, () => {
          const name = input.dataset.readerCustom;
          const value = input.type === "range" ? Number(input.value) : input.value;
          state.custom = normalizeCustom({ ...state.custom, [name]: value });
          state.theme = "custom";
          applyState();
        });
      }
      resetButton?.addEventListener("click", () => {
        try { localStorage.removeItem(storageKey); } catch (_error) {}
        state = { theme: "user-default", custom: { ...defaults } };
        applyState({ persist: false });
      });
      document.addEventListener("pointerdown", (event) => {
        const insideToggle = appearanceToggle?.contains(event.target);
        const insideQuick = quickPopover?.contains(event.target);
        const insidePanel = panel?.contains(event.target);
        if (panel?.hidden === false && !insidePanel && !insideToggle && !insideQuick) {
          setPanelOpen(false);
        }
        if (
          quickPopover?.hidden === false
          && quickPopover?.dataset.open === "true"
          && !insideQuick
          && !insideToggle
        ) {
          setQuickOpen(false);
        }
      });
      document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (panel?.hidden === false) setPanelOpen(false, true);
        else if (quickPopover?.hidden === false) setQuickOpen(false, true);
      });
      addEventListener("resize", () => {
        if (quickPopover?.hidden === false) moveQuickIndicator();
      }, { passive: true });
      applyState({ persist: false });
    })();
"""
    return (
        template.replace("__STORAGE_KEY__", json.dumps(APPEARANCE_STORAGE_KEY))
        .replace("__THEME_IDS__", json.dumps(THEME_IDS))
        .replace("__FONT_STACKS__", json.dumps(FONT_STACKS))
        .replace("__CUSTOM_DEFAULTS__", json.dumps(CUSTOM_DEFAULTS))
    )
