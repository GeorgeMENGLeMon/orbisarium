import { useId, useLayoutEffect, useRef, type CSSProperties, type RefObject } from "react";
import { Check, Monitor, Moon, PanelLeft, PanelRight, Sun, X, type LucideIcon } from "lucide-react";
import type { StreamState } from "./client";
import "./StreamSettings.css";

export type Appearance = "system" | "light" | "dark";
const appearances = [["system", "跟随系统", Monitor], ["light", "浅色", Sun], ["dark", "深色", Moon]] as const;
const hands = [["left", "Left", PanelLeft], ["right", "Right", PanelRight]] as const;
const sizes = [[14, "Small"], [16, "Medium"], [18, "Large"]] as const;

function Choices<T extends string | number>({label, options, value, disabled, onChange}: {
  label: string; options: readonly (readonly [T, string, LucideIcon?])[];
  value?: T; disabled?: boolean; onChange: (value: T) => void;
}) {
  const name = useId();
  return <fieldset className="rs-pref-row" disabled={disabled}>
    <legend>{label}</legend>
    <div className="rs-pref-track" style={{"--slots": options.length} as CSSProperties}>
      {options.map(([key, text, Icon]) => <label key={key}>
        <input type="radio" name={name} value={key} checked={key === value} onChange={() => onChange(key)}/>
        <span>{Icon && <Icon size={18} aria-hidden="true"/>}{text}</span>
      </label>)}
    </div>
    {typeof value === "number" && <output className="rs-pref-size-value">{Math.round(value / 16 * 100)}%</output>}
  </fieldset>;
}

function ThemePreview({theme}: {theme: Appearance}) {
  return <span className="rs-pref-preview" data-theme={theme} aria-hidden="true">
    <span className="rs-pref-mini-rail"><i/><i/><i/></span>
    <span className="rs-pref-mini-list"><i/><i/><i/></span>
    <span className="rs-pref-mini-page"><b/><i/><i/><i/><i/></span>
  </span>;
}

export default function StreamSettings({opener, theme, hand, disabled, fontSize = 16, onFontSize, onTheme, onHand, onClose}: {
  opener: RefObject<HTMLButtonElement | null>;
  theme: Appearance; hand?: StreamState["hand"]; disabled: boolean;
  fontSize?: number; onFontSize?: (fontSize: number) => void;
  onTheme: (theme: Appearance) => void; onHand: (hand: StreamState["hand"]) => void; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const content = useRef<HTMLElement>(null);
  const id = useId();
  const closeButton = useRef<HTMLButtonElement>(null);
  const dismiss = useRef(onClose);
  dismiss.current = onClose;

  function closeToOpener() {
    dialog.current?.close();
    opener.current?.focus({preventScroll:true});
    dismiss.current();
  }

  useLayoutEffect(() => {
    const panel = dialog.current!;
    panel.showModal();
    closeButton.current?.focus({preventScroll:true});
    return () => panel.close();
  }, []);

  return <dialog ref={dialog} className="rs-preferences" aria-labelledby={`${id}-title`}
    onCancel={e => { e.preventDefault(); closeToOpener(); }}
    onKeyDown={e => {
      if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
      e.preventDefault();
      e.stopPropagation();
      closeToOpener();
    }}>
    <aside className="rs-pref-sidebar">
      <h2 id={`${id}-title`}>设置</h2>
      <nav aria-label="设置分类">
        <a href={`#${id}-appearance`} aria-current="page" onClick={e => {
          e.preventDefault();
          content.current?.scrollTo({top:0});
          content.current?.focus({preventScroll:true});
        }}><Sun size={18} aria-hidden="true"/><span>外观</span></a>
      </nav>
    </aside>
    <button ref={closeButton} className="rs-pref-close" type="button" aria-label="关闭设置" title="关闭设置" onClick={closeToOpener}>
      <X size={20} aria-hidden="true"/>
    </button>
    <section ref={content} id={`${id}-appearance`} className="rs-pref-content" tabIndex={-1} aria-labelledby={`${id}-appearance-title`}>
      <div className="rs-pref-content-inner">
        <h3 id={`${id}-appearance-title`}>外观</h3>
        <fieldset className="rs-pref-row rs-pref-theme">
          <legend>主题</legend>
          <div className="rs-pref-themes">
            {appearances.map(([key, label, Icon]) => <label key={key}>
              <input type="radio" name={`${id}-theme`} value={key} checked={key === theme} onChange={() => onTheme(key)}/>
              <span className="rs-pref-theme-option">
                <ThemePreview theme={key}/>
                <span className="rs-pref-theme-label"><Icon size={16} aria-hidden="true"/>{label}<Check className="rs-pref-check" size={16} aria-hidden="true"/></span>
              </span>
            </label>)}
          </div>
        </fieldset>
        <Choices label="布局方向" options={hands} value={hand} disabled={disabled} onChange={onHand}/>
        <Choices label="界面大小" options={sizes} value={fontSize} disabled={!onFontSize} onChange={value => onFontSize?.(value)}/>
      </div>
    </section>
  </dialog>;
}
