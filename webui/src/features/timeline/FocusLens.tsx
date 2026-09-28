import { useEffect, useRef, useState } from "react";
import { Plus, Search, X } from "lucide-react";
import type { Timeline } from "../../api/workbench";

type Props = {
  entities: Timeline["entities"];
  selected: string[];
  onChange: (ids: string[]) => void;
};

export function FocusLens({ entities, selected, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const focused = entities.filter((entity) => selected.includes(entity.id));
  const options = entities.filter((entity) =>
    entity.name.toLocaleLowerCase().includes(query.toLocaleLowerCase()),
  );

  function dismiss() {
    setOpen(false);
    trigger.current?.focus();
  }
  function show() {
    setDraft(selected);
    setQuery("");
    setOpen(true);
  }
  useEffect(() => {
    if (!open) return;
    search.current?.focus();
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        trigger.current?.focus();
      }
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div className="focus-lens" ref={root}>
      <div className="focus-heading">
        <span>FOCUS LENS</span>
        <span>
          {selected.length ? `${selected.length} 个目标` : "人物与 Lab"}
        </span>
      </div>
      <div className="focus-chips">
        {!selected.length && <span className="focus-chip all-chip">All</span>}
        {focused.slice(0, 2).map((entity) => (
          <button
            key={entity.id}
            className="focus-chip"
            title={`移除 ${entity.name}`}
            aria-label={`移除 ${entity.name}`}
            onClick={() => onChange(selected.filter((id) => id !== entity.id))}
          >
            <span>{entity.name}</span>
            <X size={10} />
          </button>
        ))}
        {selected.length > 2 && (
          <button
            className="focus-chip"
            aria-label={`查看全部 ${selected.length} 个关注目标`}
            onClick={show}
          >
            +{selected.length - 2}
          </button>
        )}
        <button
          ref={trigger}
          className="focus-chip add-focus"
          aria-label="选择关注人物与 Lab"
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls="focus-selector"
          onClick={() => (open ? dismiss() : show())}
        >
          <Plus size={12} />
          {!selected.length && <span>Focus</span>}
        </button>
      </div>
      {open && (
        <div
          id="focus-selector"
          className="focus-selector"
          role="dialog"
          aria-label="Focus Timeline"
        >
          <header>
            <h2>Focus Timeline</h2>
            <button
              className="icon-button"
              aria-label="关闭关注选择"
              title="关闭"
              onClick={dismiss}
            >
              <X size={15} />
            </button>
          </header>
          <label className="search-field">
            <Search size={14} />
            <input
              ref={search}
              aria-label="搜索人物与 Lab"
              placeholder="搜索人物或 Lab"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <section className="focus-selected">
            <div className="focus-section-label">SELECTED ({draft.length})</div>
            <div className="focus-selected-chips">
              {entities
                .filter((entity) => draft.includes(entity.id))
                .map((entity) => (
                  <button
                    className="focus-chip"
                    key={entity.id}
                    aria-label={`取消选择 ${entity.name}`}
                    onClick={() =>
                      setDraft(draft.filter((id) => id !== entity.id))
                    }
                  >
                    <span>{entity.name}</span>
                    <X size={10} />
                  </button>
                ))}
              {!draft.length && <span className="muted">全部目标</span>}
            </div>
          </section>
          <section className="focus-options">
            <div className="focus-section-label">TRACKED TARGETS</div>
            <div className="focus-option-list">
              {options.map((entity) => (
                <label className="focus-option" key={entity.id}>
                  <span className="avatar" aria-hidden="true">
                    {entity.name.slice(0, 1)}
                  </span>
                  <span>{entity.name}</span>
                  <input
                    type="checkbox"
                    checked={draft.includes(entity.id)}
                    disabled={!draft.includes(entity.id) && draft.length >= 50}
                    title={
                      draft.length >= 50 && !draft.includes(entity.id)
                        ? "一次最多关注 50 个目标"
                        : undefined
                    }
                    onChange={(event) =>
                      setDraft(
                        event.target.checked
                          ? [...draft, entity.id]
                          : draft.filter((id) => id !== entity.id),
                      )
                    }
                  />
                </label>
              ))}
              {!options.length && <p className="muted">没有匹配的目标</p>}
            </div>
          </section>
          <footer>
            <button className="command-button" onClick={dismiss}>
              取消
            </button>
            <button
              className="command-button primary"
              onClick={() => {
                onChange(draft);
                dismiss();
              }}
            >
              应用关注
            </button>
          </footer>
        </div>
      )}
    </div>
  );
}
