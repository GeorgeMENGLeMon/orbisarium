import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Check, Crosshair, Highlighter, NotebookPen, Pencil, Trash2, X } from "lucide-react";
import { RequestError, workbenchCommand, type Annotation } from "../../api/workbench";
import type { StreamItem } from "./client";
import "./StreamHighlights.css";

type Passage = Pick<Annotation, "id" | "versionId" | "startOffset" | "endOffset" | "quoteText" | "note"> & {
  sectionId: string | null; blockId: string | null; blockText: string | null; stale: boolean;
};
type Anchor = Pick<Annotation, "startOffset" | "endOffset" | "quoteText" | "blockId"> & { sectionId: string };
type SelectionAnchor = { anchor: Anchor; block: Element; text: string; range: Range; focus: Range };
type Popup = { sequence: number; rect: () => DOMRect | null } & (
  { kind: "create"; selection: SelectionAnchor } | { kind: "saved"; row: Passage; editNote: boolean });
type Props = { item: StreamItem; children: ReactNode };

const paint = "rs-saved-passage";
const el = (node: Node) => node.nodeType === Node.ELEMENT_NODE ? node as Element : node.parentElement;
const enabledBlock = (node: Node) => {
  const nearest = el(node)?.closest("[data-annotation-block], [data-annotation-disabled]");
  return nearest?.hasAttribute("data-annotation-block") ? nearest : null;
};

function uniqueBlock(root: HTMLElement, sectionId: string | null, blockId: string | null) {
  const blocks = [...root.querySelectorAll("[data-annotation-block]")].filter(b =>
    b.closest("section[id]")?.id === sectionId && b.getAttribute("data-annotation-block") === blockId);
  return blocks.length === 1 ? blocks[0] : null;
}

function resolve(root: HTMLElement, row: Passage): Range | null {
  if (row.stale || row.blockText === null) return null;
  const block = uniqueBlock(root, row.sectionId, row.blockId);
  if (!block || block.textContent !== row.blockText ||
      row.blockText.slice(row.startOffset, row.endOffset) !== row.quoteText ||
      row.startOffset < 0 || row.endOffset > row.blockText.length || row.startOffset >= row.endOffset) return null;
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  let offset = 0, started = false;
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const end = offset + (node.textContent?.length ?? 0);
    if (!started && row.startOffset < end) { range.setStart(node, row.startOffset - offset); started = true; }
    if (started && row.endOffset <= end) {
      range.setEnd(node, row.endOffset - offset);
      return range.toString() === row.quoteText ? range : null;
    }
    offset = end;
  }
  return null;
}

function ownedSelection(root: HTMLElement) {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount !== 1 || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  return root.contains(range.commonAncestorContainer) ? selection : null;
}

function sameRange(a: Range, b: Range) {
  return a.startContainer === b.startContainer && a.startOffset === b.startOffset &&
    a.endContainer === b.endContainer && a.endOffset === b.endOffset;
}

function selectedPassage(root: HTMLElement, selection: Selection): SelectionAnchor | null {
  const range = selection.getRangeAt(0);
  const block = enabledBlock(range.startContainer), section = block?.closest("section[id]");
  const blockId = block?.getAttribute("data-annotation-block");
  if (!block || !section || !blockId || block !== enabledBlock(range.endContainer) ||
      uniqueBlock(root, section.id, blockId) !== block || !selection.focusNode) return null;
  const quoteText = range.toString();
  if (!quoteText.trim() || quoteText.length > 5000) return null;
  const before = document.createRange();
  before.selectNodeContents(block);
  before.setEnd(range.startContainer, range.startOffset);
  const startOffset = before.toString().length, endOffset = startOffset + quoteText.length;
  const text = block.textContent ?? "";
  if (text.slice(startOffset, endOffset) !== quoteText) return null;
  const focus = document.createRange();
  focus.setStart(selection.focusNode, selection.focusOffset);
  focus.collapse(true);
  return { anchor:{ sectionId:section.id, blockId, startOffset, endOffset, quoteText },
    block, text, range:range.cloneRange(), focus };
}

function focusAtStart({focus, range}: SelectionAnchor) {
  return focus.startContainer === range.startContainer && focus.startOffset === range.startOffset;
}

function selectionRect(selection: SelectionAnchor) {
  const {focus, range, block} = selection;
  const caret = focus.getBoundingClientRect();
  if (caret.height) return caret;
  const atStart = focusAtStart(selection);
  const rects = Array.from(range.getClientRects()).filter(rect => rect.width && rect.height);
  const rect = atStart ? rects[0] : rects.at(-1);
  if (!rect) return null;
  const rtl = getComputedStyle(block).direction === "rtl";
  return new DOMRect(atStart !== rtl ? rect.left : rect.right, rect.top, 0, rect.height);
}

function stillSelected(body: HTMLElement, original: SelectionAnchor) {
  if (!body.isConnected || !body.getClientRects().length) return false;
  const selection = ownedSelection(body);
  const current = selection && selectedPassage(body, selection);
  return current && current.block === original.block && current.text === original.text &&
    current.anchor.sectionId === original.anchor.sectionId && current.anchor.blockId === original.anchor.blockId &&
    current.anchor.startOffset === original.anchor.startOffset && current.anchor.endOffset === original.anchor.endOffset;
}

export function StreamHighlights(props: Props) {
  return <PassageReader key={JSON.stringify([props.item.id, props.item.versionId])} {...props}/>;
}

function PassageReader({ item, children }: Props) {
  const host = useRef<HTMLDivElement>(null), body = useRef<HTMLDivElement>(null);
  const [rows, setRows] = useState<Passage[]>([]);
  const [ranges, setRanges] = useState<Map<string, Range>>(new Map());
  const [ready, setReady] = useState(false);
  const [popup, setPopup] = useState<Popup | null>(null), [message, setMessage] = useState("");
  const nextPopup = useRef(0);
  const selectingWithMouse = useRef(false), located = useRef<Range | null>(null);
  const [attempt, retry] = useState(0);
  const command = useCallback((args: Record<string, unknown>) =>
    workbenchCommand<Passage[]>("/reading-stream/highlights", "POST",
      { ...args, itemId: item.id, versionId: item.versionId }), [item.id, item.versionId]);
  useEffect(() => {
    let current = true;
    command({op:"list"}).then(result => {
      if (current) { setRows(result); setReady(true); setMessage(""); }
    }).catch(() => { if (current) setMessage("高亮未能载入。"); });
    return () => { current = false; };
  }, [command, attempt]);

  useLayoutEffect(() => {
    const root = body.current!;
    function redraw() {
      const next = new Map<string, Range>();
      for (const row of rows) {
        const range = row.versionId === item.versionId && resolve(root, row);
        if (range) next.set(row.id, range);
      }
      if (globalThis.CSS?.highlights) CSS.highlights.set(paint, new Highlight(...next.values()));
      setRanges(next);
    }
    redraw();
    const observer = new MutationObserver(redraw);
    observer.observe(root, { childList:true, subtree:true, characterData:true, attributes:true,
      attributeFilter:["data-annotation-block", "data-annotation-disabled", "id"] });
    return () => { observer.disconnect(); globalThis.CSS?.highlights?.delete(paint); };
  }, [rows, item.versionId]);

  const close = useCallback((sequence: number) =>
    setPopup(current => current?.sequence === sequence ? null : current), []);

  const capture = useCallback(() => {
    const root = body.current;
    if (!ready || !root || selectingWithMouse.current) return;
    const selection = ownedSelection(root);
    if (!selection) located.current = null;
    const passage = selection && root.getClientRects().length &&
      !(located.current && sameRange(located.current, selection.getRangeAt(0)))
      ? selectedPassage(root, selection) : null;
    const next: Popup | null = passage && { kind:"create", sequence:++nextPopup.current,
      selection:passage, rect:() => selectionRect(passage) };
    setPopup(current => {
      if (current?.kind === "saved") return current;
      if (current && passage && sameRange(current.selection.range, passage.range) &&
          sameRange(current.selection.focus, passage.focus)) return current;
      return next;
    });
  }, [ready]);

  useEffect(() => {
    function pointerDown(event: PointerEvent) {
      if (!(event.target instanceof Element) || event.target.closest(".rs-passage-popup")) return;
      const root = body.current;
      if (!root) return;
      const inside = root.contains(event.target);
      if (!inside) ownedSelection(root)?.removeAllRanges();
      located.current = null;
      selectingWithMouse.current = inside && event.pointerType === "mouse";
      setPopup(null);
    }
    function pointerEnd(event: PointerEvent) {
      const wasSelecting = selectingWithMouse.current;
      selectingWithMouse.current = false;
      if (wasSelecting || body.current?.contains(event.target as Node)) capture();
    }
    function keyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      if (body.current) ownedSelection(body.current)?.removeAllRanges();
      setPopup(null);
    }
    document.addEventListener("selectionchange", capture);
    document.addEventListener("pointerdown", pointerDown, true);
    document.addEventListener("pointerup", pointerEnd);
    document.addEventListener("pointercancel", pointerEnd);
    document.addEventListener("keydown", keyDown);
    return () => {
      document.removeEventListener("selectionchange", capture);
      document.removeEventListener("pointerdown", pointerDown, true);
      document.removeEventListener("pointerup", pointerEnd);
      document.removeEventListener("pointercancel", pointerEnd);
      document.removeEventListener("keydown", keyDown);
    };
  }, [capture]);

  useLayoutEffect(() => {
    const root = body.current!;
    return () => { ownedSelection(root)?.removeAllRanges(); };
  }, []);

  function saved(row: Passage, rect: Popup["rect"], editNote = false) {
    setMessage("");
    setPopup({kind:"saved", sequence:++nextPopup.current, row, rect, editNote});
  }

  function locate(row: Passage) {
    const range = body.current && resolve(body.current, row);
    if (!range) { setMessage("未能在这一版正文中精确定位。"); return; }
    const reader = host.current?.closest(".rs-reader");
    if (reader) reader.scrollTop += range.getBoundingClientRect().top -
      reader.getBoundingClientRect().top - reader.clientHeight / 3;
    else el(range.startContainer)?.scrollIntoView({block:"center"});
    located.current = range.cloneRange();
    const sel = window.getSelection();
    sel?.removeAllRanges(); sel?.addRange(range);
  }

  return <div className="rs-passages" ref={host}>
    {rows.length > 0 && <details className="rs-passage-book"><summary><NotebookPen size={15}/>
      我的高亮 · {rows.length}</summary><ol>{rows.map(row =>
      <li key={row.id}><blockquote>{row.quoteText}</blockquote>{row.note && <p>{row.note}</p>}
        {!ranges.has(row.id) && <small>{row.stale ? "来自其他版本，未定位" : "当前正文未能精确定位"}</small>}
        <div>{ranges.has(row.id) && <button type="button" onClick={() => locate(row)}><Crosshair size={14}/>定位</button>}
          {!row.stale && <button type="button" onClick={e => {
            const trigger = e.currentTarget;
            saved(row, () => trigger.getBoundingClientRect(), true);
          }}>
            <Pencil size={14}/>{row.note ? "编辑批注" : "添加批注"}</button>}</div></li>)}</ol></details>}
    {rows.length > 0 && !globalThis.CSS?.highlights &&
      <small>此浏览器不能常显高亮，可在“我的高亮”中定位选区。</small>}
    {message && <div className="rs-passage-status" role="status">{message}
      {!ready ?
        <button type="button" onClick={() => { setPopup(null); retry(n => n + 1); }}>重新载入高亮</button> :
        <button type="button" aria-label="关闭提示" onClick={() => setMessage("")}><X size={14}/></button>}</div>}
    <div ref={body} onKeyUp={e => { if (e.key !== "Escape") capture(); }}
      onClick={e => {
        if ((e.target as Element).closest("a,button")) return;
        const {clientX, clientY} = e;
        function openMark() {
          if (!body.current?.getClientRects().length || !window.getSelection()?.isCollapsed) return;
          for (const [id, range] of ranges) {
            const rects = Array.from(range.getClientRects());
            const index = rects.findIndex(rect => clientX >= rect.left &&
              clientX <= rect.right && clientY >= rect.top && clientY <= rect.bottom);
            const row = index >= 0 && rows.find(row => row.id === id);
            if (!row) continue;
            const offset = clientX - rects[index].left;
            saved(row, () => {
              const rect = range.getClientRects()[index];
              return rect ? new DOMRect(rect.left + Math.min(offset,rect.width), rect.top, 0, rect.height) : null;
            });
            break;
          }
        }
        // Chromium may collapse an earlier native selection after dispatching click.
        if (window.getSelection()?.isCollapsed) openMark();
        else requestAnimationFrame(openMark);
      }}>{children}</div>
    {popup && body.current && <PassagePopup key={popup.sequence} popup={popup} body={body.current}
      command={command} onRows={setRows} onClose={close}/>}
  </div>;
}

type Review = null | "changed" | "gone" | { latest: string | null };

function PassagePopup({popup, body, command, onRows, onClose}: {
  popup: Popup; body: HTMLElement; command: (args: Record<string, unknown>) => Promise<Passage[]>;
  onRows: (rows: Passage[]) => void; onClose: (sequence: number) => void;
}) {
  const surface = useRef<HTMLDivElement>(null), textarea = useRef<HTMLTextAreaElement>(null);
  const [editNote, setEditNote] = useState(popup.kind === "saved" && popup.editNote);
  const [note, setNote] = useState(popup.kind === "saved" ? popup.row.note ?? "" : "");
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState<Review>(null), [error, setError] = useState("");
  const compared = review !== null && typeof review === "object";
  const close = () => onClose(popup.sequence);

  useLayoutEffect(() => {
    const panel = surface.current!;
    const reader = body.closest<HTMLElement>(".rs-reader");
    const viewport = window.visualViewport;
    const gap = 6;
    function place() {
      const clip = reader?.getBoundingClientRect();
      if (!body.getClientRects().length || (clip && !clip.height)) {
        ownedSelection(body)?.removeAllRanges();
        onClose(popup.sequence);
        return;
      }
      const anchor = popup.rect();
      const x = viewport?.offsetLeft ?? 0, y = viewport?.offsetTop ?? 0;
      const left = Math.max(x, clip?.left ?? x) + gap;
      const right = Math.min(x + (viewport?.width ?? window.innerWidth),
        clip && reader ? clip.left + reader.clientWidth : Infinity) - gap;
      const top = Math.max(y, clip?.top ?? y) + gap;
      const bottom = Math.min(y + (viewport?.height ?? window.innerHeight),
        clip && reader ? clip.top + reader.clientHeight : Infinity) - gap;
      if (!anchor || right <= left || bottom <= top || (!editNote &&
          (anchor.right < left - gap || anchor.left > right + gap || anchor.bottom < top - gap || anchor.top > bottom + gap))) {
        panel.style.visibility = "hidden";
        return;
      }
      panel.style.maxWidth = `${Math.min(280,right - left)}px`;
      panel.style.maxHeight = `${bottom - top}px`;
      const {width,height} = panel.getBoundingClientRect();
      // Open away from the selected lines, then flip if that side lacks room.
      const handleGap = popup.kind === "create" && matchMedia("(pointer: coarse)").matches ? 14 : gap;
      const below = anchor.bottom + handleGap, above = anchor.top - height - gap;
      const preferAbove = popup.kind === "create" && focusAtStart(popup.selection);
      const preferred = above >= top && (preferAbove || below + height > bottom) ? above : below;
      panel.style.left = `${Math.max(left, Math.min(anchor.left, right - width))}px`;
      panel.style.top = `${Math.max(top, Math.min(preferred, bottom - height))}px`;
      panel.style.visibility = "visible";
    }
    place();
    const observer = new ResizeObserver(place);
    observer.observe(panel);
    observer.observe(body);
    if (reader) observer.observe(reader);
    document.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    viewport?.addEventListener("resize", place);
    viewport?.addEventListener("scroll", place);
    return () => {
      observer.disconnect();
      document.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
      viewport?.removeEventListener("resize", place);
      viewport?.removeEventListener("scroll", place);
    };
  }, [body, editNote, onClose, popup]);

  useLayoutEffect(() => { if (editNote) textarea.current?.focus({preventScroll:true}); }, [editNote]);

  async function compare() {
    if (popup.kind !== "saved" || busy) return;
    setBusy(true); setError("");
    try {
      const result = await command({op:"list"});
      onRows(result);
      const row = result.find(r => !r.stale && r.id === popup.row.id && r.versionId === popup.row.versionId);
      if (surface.current) setReview(row ? {latest:row.note} : "gone");
    } catch {
      if (surface.current) setError("未能读取最新批注，可以重试。");
    } finally { if (surface.current) setBusy(false); }
  }

  async function save(op: "create" | "update" | "delete") {
    if (busy || review === "changed" || review === "gone") return;
    setBusy(true); setError("");
    try {
      let args;
      if (popup.kind === "create") {
        const {selection} = popup;
        const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(selection.text));
        if (!surface.current || !stillSelected(body, selection)) { close(); return; }
        const blockHash = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
        args = { op, ...selection.anchor, blockHash };
      } else args = { op, id:popup.row.id, expectedNote:compared ? review.latest : popup.row.note,
        ...(op === "update" ? {note:note.trim() ? note : null} : {}) };
      onRows(await command(args));
      if (surface.current) {
        if (popup.kind === "create" && stillSelected(body, popup.selection)) ownedSelection(body)?.removeAllRanges();
        close();
      }
    } catch (e) {
      if (!surface.current) return;
      if (popup.kind === "saved" && e instanceof RequestError && (e.status === 409 || e.status === 404)) {
        setReview(e.status === 409 ? "changed" : "gone");
      } else setError(e instanceof RequestError && e.status === 409
        ? "无法确认这段文字的原文位置，未保存。"
        : op === "delete" ? "未能确认移除结果，可以重试。" : "未能确认保存结果，可以重试。");
    } finally { if (surface.current) setBusy(false); }
  }

  return <div ref={surface} className="rs-passage-popup" role="group" aria-label="段落高亮">
    {popup.kind === "create" ? <button type="button" disabled={busy} onPointerDown={e => e.preventDefault()}
      onClick={() => void save("create")}><Highlighter size={16}/>高亮选区</button> : <>
      {editNote && <textarea ref={textarea} aria-label="段落批注" placeholder="写下批注…" maxLength={4000}
        disabled={busy} value={note} onChange={e => setNote(e.target.value)}/>}
      {review === "changed" && <div role="status">批注已被其他编辑者修改。本次操作未执行。{editNote && "草稿已保留。"}
        <button type="button" disabled={busy} onClick={() => void compare()}>对照最新批注</button></div>}
      {review === "gone" && <div role="status">这条高亮已移除或不在当前版本。{editNote && "草稿仍可选中复制。"}</div>}
      {compared && <div className="rs-passage-comparison"><small>当前已保存的批注</small><p>{review.latest ?? "（无批注）"}</p>
        {editNote && <button type="button" disabled={busy} onClick={close}>保留已保存的批注，放弃草稿</button>}</div>}
      {(review === null || compared) && <div className="rs-passage-actions">
        {editNote ? <button type="button" disabled={busy} onClick={() => void save("update")}>
          <Check size={15}/>{compared ? "保存我的草稿" : "保存批注"}</button> :
          <button type="button" disabled={busy} onClick={() => {
            if (compared) setNote(review.latest ?? "");
            setEditNote(true);
          }}><Pencil size={15}/>{(compared ? review.latest : popup.row.note) ? "编辑批注" : "添加批注"}</button>}
        <button type="button" disabled={busy} onClick={() => void save("delete")}>
          <Trash2 size={15}/>移除高亮</button></div>}</>}
    {error && <div role="status">{error}</div>}
    <button type="button" aria-label="关闭高亮工具" title="关闭" onClick={close}><X size={15}/></button>
  </div>;
}
