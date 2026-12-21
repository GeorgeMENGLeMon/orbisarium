import { useCallback, useId, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { ArrowRight, ArrowUp, AtSign, Check, ChevronDown, FileText, FolderOpen, Gauge, GitCompareArrows, Globe, HardDrive, Library, ListTree, MessageCircle, Mic, Paperclip, Plus, Slash, Sparkles, Square, Wrench, X } from "lucide-react";
import { publicationDay } from "../reader/sourceMarkupPolicy";
import { getLibrary, type AgentModelOption, type LibraryProfile, type ReadingStreamPageRef, type StreamItem } from "./client";
import { describeReadingHit, readingProfiles, type ReadingProfileId } from "./readingInstructions";
import { answerReadingArticle, askReadingArticle, converseWithIon, openReadingVersion, runReadingAgent, searchReadingLibrary, synthesizeReadingSources, type ArticleAnswer, type ArticleOutline, type ConversationReply, type ReadingOpenIntent, type ReadingSearchHit, type SynthesisResult, type ToolReceipt } from "./readingToolHarness";
import { useBrowserDictation } from "./useBrowserDictation";
import { excerptLocalFiles, fileAccept, fileLimit, readLocalFiles, type ReadingFile } from "./localReadingFiles";
import { BrowserContextPicker, BudgetUsage, DriveContextPicker } from "./LocalContextPicker";
import "./ReadingRecall.css";

type Mode = "local" | "openai" | "ollama";
const queryLimit = 512; // StreamSearchRequest.query counts Unicode code points.
type Turn = {question: string; answer: string; outline?: ArticleOutline; grounded?: ArticleAnswer; entity?: Pick<LibraryProfile, "id" | "name">};
export type OpenedRecall = {hit: ReadingSearchHit; mode?: Mode; turn?: Turn};
type CandidateList = {hits: ReadingSearchHit[]; query: string; message: string; mode: Mode};
// The reader owns this state per exact version (or library view), not in browser storage.
export type RecallChoices = {turns: Turn[]; list?: CandidateList};
type Jump = (id:string, section?:string, version?:string, quote?:string) => void;
type Result = {kind: "message" | "error"; text: string};
type Phase = {kind: "article" | "search" | "open" | "synthesis" | "conversation"; question: string};
export type ReadingSynthesis = {question: string; result: SynthesisResult};
export type IonConversationTurn = {question: string; reply: ConversationReply; title?: string};
export type ReadingRecallProps = {
  draft: string; onDraft: (text: string) => void;
  input: RefObject<HTMLInputElement | HTMLTextAreaElement | null>;
  allowAssistedSearch?: boolean;
  assistedSearchProvider?: "openai" | "ollama" | null;
  cloudSelected?: boolean;
  onCloudSelected?: (enabled: boolean) => void;
  agentModels?: readonly AgentModelOption[];
  selectedModel?: string;
  onSelectedModel?: (modelId: string) => void;
  library?: readonly StreamItem[];
  activeRef?: ReadingStreamPageRef;
  profile: ReadingProfileId; onProfile: (id: ReadingProfileId) => void;
  opened?: OpenedRecall; onClear: () => void;
  choices?: RecallChoices; onChoices: (choices: RecallChoices | undefined) => void;
  onOpen: (ref: ReadingStreamPageRef, response: OpenedRecall) => boolean;
  onJump: Jump;
  onOpenProfile?: (id: string) => void;
  synthesis?: ReadingSynthesis;
  onSynthesis?: (value: ReadingSynthesis) => void;
  hasSynthesisLink?: boolean;
  conversation?: IonConversationTurn[];
  onConversation?: (turn: IonConversationTurn) => void;
};

function localDay(now: Date) {
  const two = (n: number) => String(n).padStart(2,"0");
  return [now.getFullYear(),two(now.getMonth()+1),two(now.getDate())].join("-");
}

export function ReadingReply({opened, profile, onJump, current = true}: {opened: OpenedRecall; profile: ReadingProfileId; onJump: Jump; current?: boolean}) {
  const {hit} = opened, {example} = hit;
  return <div className="rs-reply colleague-reply" data-testid={current ? "stream-recall-response" : undefined} role={current ? "status" : undefined}>
    <div className="rs-reply-meta">已打开此版本 · {opened.mode === "openai" ? "OpenAI 检索 · " : opened.mode === "ollama" ? "本机模型 · " : ""}{readingProfiles.find(p => p.id === profile)?.label}</div>
    <strong className="colleague-reply-title">{hit.title}</strong>
    <p>{describeReadingHit(profile, hit)}</p>
    {profile === "explain" && example && <button type="button" className="rs-example"
      onClick={() => onJump(hit.itemId,example.sectionId,hit.versionId,example.quote)}>定位原文例子<ArrowRight size={15} aria-hidden="true"/></button>}
  </div>;
}

function TurnAnswer({turn, current, onJump, onOpenProfile}: {turn: Turn; current?: boolean; onJump: Jump; onOpenProfile?: (id: string) => void}) {
  const outline = turn.outline;
  const entity = turn.entity;
  if (turn.grounded) {
    const {active, citation} = turn.grounded;
    return <div data-testid={current ? "recall-grounded-answer" : undefined}>
      {citation && <div className="rs-reply-meta">OpenAI 回答 · 当前原文</div>}
      <p>{turn.answer}</p>
      {citation && <button type="button" className="rs-example" onClick={() =>
        onJump(active.itemId,citation.sectionId,active.versionId,citation.quote)}>
        定位原文依据<ArrowRight size={15} aria-hidden="true"/>
      </button>}
      {citation && <blockquote>{citation.quote}</blockquote>}
    </div>;
  }
  if (!outline) return <><p>{turn.answer}</p>{entity && onOpenProfile &&
    <button type="button" className="rs-example" onClick={() => onOpenProfile(entity.id)}>
      打开 {entity.name} 的档案<ArrowRight size={15} aria-hidden="true"/>
    </button>}</>;
  return <div className="recall-outline" data-testid={current ? "recall-article-outline" : undefined}>
    <strong>{outline.title}</strong>
    {outline.sections.length ? <ol>{outline.sections.map(s => <li key={s.sectionId}>
      <button type="button" onClick={() => onJump(outline.active.itemId,s.sectionId,outline.active.versionId)}>
        {s.heading}<ArrowRight size={13} aria-hidden="true"/></button>
    </li>)}</ol> : <p>这个版本没有可跳转的章节。</p>}
  </div>;
}

function requestedProfileName(query: string) {
  return query.match(/^(?:帮我\s*)?(?:(?:找一下|查找|找|打开|查看)\s*)?(.+?)\s*(?:的\s*)?(?:档案|资料卡)[。！？?]?$/u)?.[1] ??
    query.match(/^(?:(?:find|show|open)(?: me)?\s+)?(.+?)(?:'s)?\s+(?:Library\s+)?profile[.!?]?$/i)?.[1];
}

const nameKey = (name: string) => name.normalize("NFKC").trim().replace(/\s+/g," ").toLowerCase();

const sourceQuestion = /^(?:请\s*)?(?:根据(?:这篇)?原文|按(?:这篇)?原文|本文|这篇(?:文章|论文)|(?:based on |according to )?this (?:article|paper)\b)/iu;
const synthesisQuestion = /^(?:请\s*)?(?:跨文章综合|(?:综合|对照|比较)这篇|compare this (?:report|paper|article)\b)/iu;
const synthesisLabels = {report_fact:"报道所述",paper_fact:"论文所述",inference:"联合推断"};
const lookupQuestion = /^(?:请\s*)?(?:(?:你能|可以|能不能)\s*)?(?:帮我\s*)?(?:找|搜索|查找|检索|打开|(?:find|open|search|show me)\b)/iu;
const limitHistory = (text: string) => Array.from(text).slice(0,320).join("");

function ToolTraceDisclosure({ trace }: { trace?: ToolReceipt[] }) {
  if (!trace || !trace.length) return null;
  return <details className="ion-tool-trace">
    <summary><Wrench size={12} aria-hidden="true" />Harness 工具回执（{trace.length} 步 · {trace.map(t => t.label).join(" → ")}）</summary>
    <ul>{trace.map((step, i) => <li key={i}>
      <strong>{step.label}</strong> <code>{step.tool}</code> · {step.summary} <span>({step.elapsedMs}ms)</span>
    </li>)}</ul>
  </details>;
}

export default function ReadingRecall({draft, onDraft, input, opened, onClear, choices, onChoices, profile, onProfile, onOpen, onJump, onOpenProfile, activeRef: readerRef, library, allowAssistedSearch = false, assistedSearchProvider, cloudSelected, onCloudSelected, agentModels, selectedModel, onSelectedModel, synthesis, onSynthesis, hasSynthesisLink, conversation, onConversation}: ReadingRecallProps) {
  const [mention, setMention] = useState<StreamItem>();
  const [files, setFiles] = useState<ReadingFile[]>([]);
  const [loadingFiles, setLoadingFiles] = useState(false);
  const pickingFiles = useRef(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const activeRef = mention ? {itemId:mention.id,versionId:mention.versionId} : readerRef;
  const [result, setResult] = useState<Result>();
  const [selectedMode, setMode] = useState<Mode>("local");
  const hasModelCatalog = Boolean(agentModels && agentModels.length > 0);
  const activeModel = agentModels?.find(m => m.id === selectedModel)
    ?? agentModels?.find(m => m.mode === "local")
    ?? agentModels?.[0];
  const provider = allowAssistedSearch ? assistedSearchProvider ?? "openai" : null;
  const mode: Mode = files.length ? "local" : hasModelCatalog
    ? (activeModel?.mode === "openai" && activeModel.available ? "openai" : "local")
    : provider === "openai" && cloudSelected !== undefined
      ? cloudSelected ? "openai" : "local"
      : selectedMode === provider ? selectedMode : "local";
  const linkedDocument = library?.find(item => item.id === activeRef?.itemId && item.versionId === activeRef?.versionId);
  const canConverse = (hasModelCatalog ? Boolean(agentModels?.some(m => m.mode === "openai" && m.available)) : provider === "openai") && !!onConversation;
  const activeModelId = hasModelCatalog && activeModel?.mode === "openai" ? activeModel.id : undefined;
  const [agentDisabled, setAgentDisabled] = useState(false);
  const unavailable = mode === "openai" && agentDisabled;
  const query = draft.trim();
  const tooLong = Array.from(query).length > queryLimit;
  const [phase, setPhase] = useState<Phase | null>(null);
  const [popover, setPopover] = useState<"options" | "catalog" | "mentions" | "actions" | "browser" | "drive" | "usage" | "voice" | "models" | "transfer" | null>(null);
  const [catalogQuery, setCatalogQuery] = useState("");
  const popoverId = useId();
  const popoverPanel = useRef<HTMLDivElement>(null);
  const catalogInput = useRef<HTMLInputElement>(null);
  const consentButton = useRef<HTMLButtonElement>(null);
  const plusButton = useRef<HTMLButtonElement>(null);
  const modelButton = useRef<HTMLButtonElement>(null);
  const latestDraft = useRef(draft);
  useLayoutEffect(() => { latestDraft.current = draft; }, [draft]);
  const voice = useBrowserDictation(text => {
    const previous = latestDraft.current;
    latestDraft.current = previous + (previous && !/\s$/.test(previous) ? " " : "") + text;
    onDraft(latestDraft.current);
  });
  const dictating = voice.state !== "idle";
  const catalogNeedle = catalogQuery.trim().toLocaleLowerCase();
  const catalogItems = library?.filter(item => [item.title,item.publisher,item.author ?? "",...item.sections.flatMap(section => [section.heading,section.body])]
    .some(text => text.toLocaleLowerCase().includes(catalogNeedle))) ?? [];
  const toolbarMic = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  function showMenu(name: typeof popover, trigger?: HTMLElement | null) {
    if (trigger) returnFocus.current = trigger;
    setPopover(name);
  }
  function closePopover() {
    setPopover(null);
    (returnFocus.current ?? plusButton.current)?.focus({preventScroll:true});
  }
  useLayoutEffect(() => {
    if (!popover) return;
    const first = popover === "browser" ? popoverPanel.current?.querySelector("input") : popover === "catalog" || popover === "mentions" ? catalogInput.current : popover === "voice" ? consentButton.current :
      popoverPanel.current?.querySelector<HTMLElement>("button:not(:disabled), select");
    first?.focus({preventScroll:true});
    const panel = popoverPanel.current, form = panel?.closest("form");
    const anchor = popover === "models" || popover === "usage" ? modelButton.current : popover === "voice" ? toolbarMic.current :
      popover === "transfer" && returnFocus.current?.classList.contains("ion-cloud-disclosure") ? returnFocus.current :
      popover === "transfer" ? modelButton.current : plusButton.current;
    const place = () => {
      if (!panel || !form || !anchor) return;
      const bounds = form.getBoundingClientRect(), button = anchor.getBoundingClientRect();
      if (!bounds.width) return;
      const width = Math.min(bounds.width - 16, popover === "options" ? 188 : popover === "actions" ? 242 : 310);
      panel.style.width = width + "px";
      panel.style.left = Math.max(8,Math.min(button.left - bounds.left,bounds.width - width - 8)) + "px";
      panel.style.bottom = (bounds.bottom - button.top + 6) + "px";
      const top = form.closest(".ion-body")?.getBoundingClientRect().top ?? 0;
      panel.style.maxHeight = Math.max(60,Math.min(380, button.top - top - 14)) + "px";
    };
    place();
    const resize = typeof ResizeObserver !== "undefined" ? new ResizeObserver(place) : null;
    if (form) resize?.observe(form);
    if (form?.closest(".ion-body")) resize?.observe(form.closest(".ion-body")!);
    window.addEventListener("resize",place);
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !popoverPanel.current?.contains(event.target) &&
        !plusButton.current?.contains(event.target) && !modelButton.current?.contains(event.target) && !toolbarMic.current?.contains(event.target) && !returnFocus.current?.contains(event.target)) setPopover(null);
    };
    document.addEventListener("pointerdown",dismiss);
    return () => {document.removeEventListener("pointerdown",dismiss); window.removeEventListener("resize",place); resize?.disconnect();};
  }, [popover]);
  const arrival = opened?.turn;
  const hasArrival = arrival && !choices?.turns.includes(arrival);
  const turns = hasArrival ? [...(choices?.turns ?? []), arrival] : choices?.turns ?? [];
  // An exact open may remount the panel on its destination; retain its question there too.
  useLayoutEffect(() => {
    if (arrival && !choices?.turns.includes(arrival))
      onChoices({turns:[...(choices?.turns ?? []),arrival],list:choices?.list});
  }, [arrival, choices, onChoices]);
  const last = turns.at(-1);
  const pending = useRef<AbortController | null>(null);
  const open = useRef(onOpen);
  const field = useRef<HTMLTextAreaElement>(null);
  const bindField = useCallback((node: HTMLTextAreaElement | null) => { field.current = input.current = node; }, [input]);
  const transcript = useRef<HTMLElement>(null);
  const newestTurn = useRef<HTMLDivElement>(null);
  const synthesisTurn = useRef<HTMLDivElement>(null);
  const conversationTurn = useRef<HTMLDivElement>(null);
  const positioned = useRef(false);
  const pendingQuestion = phase?.question;
  useLayoutEffect(() => { open.current = onOpen; });
  // The owner keys this composer to the exact visible version. Leaving it revokes foreground navigation.
  useLayoutEffect(() => { setPhase(null); return () => pending.current?.abort(); }, [mode]);
  useLayoutEffect(() => { field.current?.focus({preventScroll:true}); }, []);
  useLayoutEffect(() => {
    if (!pendingQuestion && positioned.current) return;
    positioned.current = true;
    const scroll = transcript.current, turn = newestTurn.current;
    // Reveal the new question without jumping past the beginning of a long answer.
    if (scroll && turn) scroll.scrollTop += turn.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 8;
  }, [pendingQuestion]);
  useLayoutEffect(() => {
    const scroll = transcript.current, turn = synthesisTurn.current;
    if (scroll && turn) scroll.scrollTop += turn.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 8;
  }, [synthesis]);
  useLayoutEffect(() => {
    const scroll = transcript.current, turn = conversationTurn.current;
    if (scroll && turn) scroll.scrollTop += turn.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 8;
  }, [conversation]);

  async function attachFiles(selection: FileList | null) {
    if (!selection?.length || pickingFiles.current) return;
    pickingFiles.current = true;
    setLoadingFiles(true);
    setPopover(null);
    const picked = Array.from(selection);
    try {
      const {files: next, skipped} = await readLocalFiles(picked, files);
      setFiles(next);
      setResult(skipped ? {kind:"message",text:`已略过 ${skipped} 项。可选择最多 16 个非隐藏文本文件，每个不超过 256 KB。`} : undefined);
    } finally {
      pickingFiles.current = false; setLoadingFiles(false);
      if (fileInput.current) fileInput.current.value = "";
      if (folderInput.current) folderInput.current.value = "";
      field.current?.focus({preventScroll:true});
    }
  }

  function reportError(error: unknown, token: AbortController) {
    if (token.signal.aborted) return;
    const stale = error && typeof error === "object" && "status" in error && (error.status === 409 || error.status === 404);
    setResult({kind:"error",text: stale ? "这个版本已不可用，没有切换文章。请重新查找。" : "未能完成本次查找。请重试。"});
  }
  function begin() {
    pending.current?.abort();
    const token = new AbortController();
    pending.current = token;
    return token;
  }
  function applyIntent(hit: ReadingSearchHit, receipt: ReadingOpenIntent, source: Mode, question: string, list?: CandidateList, preserveDraft = false) {
    const verified = {...hit,title:receipt.title,publisher:receipt.publisher,example:receipt.example};
    const turn = {question,answer:`已打开《${verified.title}》。\n${describeReadingHit(profile,verified)}`};
    if (!open.current(receipt, {mode:source,hit:verified,turn})) {
      setResult({kind:"error",text:"这个版本已不可用，没有切换文章。请重新查找。"});
      return;
    }
    if (turn) {
      onChoices({turns:[...turns,turn],list});
      if (!list && !preserveDraft) onDraft("");
    }
  }
  async function choose(hit: ReadingSearchHit, token: AbortController, source: Mode, question: string, list?: CandidateList, preserveDraft = false) {
    setPhase({kind:"open",question}); setResult(undefined);
    try {
      const receipt = await openReadingVersion({itemId:hit.itemId,versionId:hit.versionId},token.signal);
      if (token.signal.aborted) return;
      applyIntent(hit,receipt,source,question,list,preserveDraft);
    } catch (error) { reportError(error,token); }
    finally { if (!token.signal.aborted) setPhase(null); }
  }
  async function submit(requested = query) {
    const query = requested;
    if (!query || Array.from(query).length > queryLimit || phase || unavailable || dictating || pickingFiles.current) return;
    setPopover(null);
    if (files.length) {
      const localSources = mention ? [...files, {name:mention.title,text:mention.sections.map(s => s.body).join("\n")}] : files;
      onClear(); setResult(undefined);
      onChoices({turns:[...turns,{question:query,answer:"本机附件摘录\n\n"+excerptLocalFiles(query,localSources)}]});
      onDraft("");
      return;
    }
    const token = begin();
    const fromSource = mode === "openai" && (!!mention || sourceQuestion.test(query));
    const compare = synthesisQuestion.test(query);
    const wantsChat = canConverse && !compare && !lookupQuestion.test(query)
      && !library?.some(item => nameKey(item.title) === nameKey(query))
      && (!fromSource || linkedDocument?.kind === "idea" || linkedDocument?.kind === "report");
    const chat = mode === "openai" && wantsChat;
    setPhase({kind:compare ? "synthesis" : chat ? "conversation" :
      activeRef && (mode !== "openai" || fromSource) ? "article" : "search",question:query}); setResult(undefined);
    onChoices({turns}); onClear();
    try {
      if (compare) {
        if (!activeRef || mode !== "openai" || !onSynthesis) {
          setResult({kind:"message",text:"请先打开一篇已关联论文的报道，然后选用 OpenAI 辅助检索。"}); return;
        }
        const summary = activeModelId
          ? await synthesizeReadingSources(query,activeRef,token.signal,activeModelId)
          : await synthesizeReadingSources(query,activeRef,token.signal);
        if (token.signal.aborted) return;
        if (summary.status !== "synthesized") {
          setResult({kind:"message",text:summary.message}); return;
        }
        onSynthesis({question:query,result:summary}); onDraft(""); return;
      }
      const entityName = onOpenProfile ? requestedProfileName(query) : undefined;
      if (entityName) {
        const {profiles} = await getLibrary();
        if (token.signal.aborted) return;
        const matches = profiles.filter(entity => nameKey(entity.name) === nameKey(entityName));
        const entity = matches.length === 1 ? matches[0] : undefined;
        const latest = entity?.activity[0];
        const answer = entity
          ? `${entity.name} · ${entity.channels.length} 个已关联入口。${latest ? `最近收录：${latest.title}（${publicationDay(latest.publishedAt)}）。` : "档案还没有已收录动态。"}`
          : matches.length ? "Library 中有同名对象，请到 Library 里核对档案。" : "Library 中还没有这个已保存的档案。";
        onChoices({turns:[...turns,{question:query,answer,entity:entity && {id:entity.id,name:entity.name}}]});
        onDraft(""); return;
      }
      if (fromSource && !activeRef && !chat) {
        setResult({kind:"message",text:"请先打开要提问的原文。"}); return;
      }
      if (activeRef && (mode !== "openai" || fromSource || chat)) {
        const article = await askReadingArticle(query,activeRef,token.signal);
        if (token.signal.aborted) return;
        if (article.status === "outline") {
          onChoices({turns:[...turns,{question:query,answer:article.title,outline:article}]});
          onDraft(""); return;
        }
        if (fromSource && !chat) {
          const grounded = activeModelId
            ? await answerReadingArticle(query,activeRef,token.signal,activeModelId)
            : await answerReadingArticle(query,activeRef,token.signal);
          if (token.signal.aborted) return;
          onChoices({turns:[...turns,{question:query,answer:grounded.answer,grounded}]});
          onDraft(""); return;
        }
        if (mention && mode === "local") {
          onChoices({turns:[...turns,{question:query,answer:excerptLocalFiles(query,[{name:mention.title,text:mention.sections.map(s => s.body).join("\n")}])}]});
          onDraft(""); return;
        }
        setPhase({kind:"search",question:query});
      }
      if (chat && onConversation) {
        setPhase({kind:"conversation",question:query});
        const history = (conversation ?? []).filter(({reply}) =>
          (reply.active?.itemId ?? null) === (activeRef?.itemId ?? null) &&
          (reply.active?.versionId ?? null) === (activeRef?.versionId ?? null))
          .slice(-2).map(turn => ({question:limitHistory(turn.question),answer:limitHistory(turn.reply.answer)}));
        const reply = activeModelId
          ? await converseWithIon(query,activeRef,history,token.signal,activeModelId)
          : await converseWithIon(query,activeRef,history,token.signal);
        if (token.signal.aborted) return;
        onConversation({question:query,reply,title:linkedDocument?.title});
        onDraft(""); return;
      }
      if (wantsChat && /[?？]$|^(?:你好|嗨|hi\b|hello\b|你怎么看|你觉得|为什么|那么|那)/iu.test(query)) {
        setResult({kind:"message",text: hasModelCatalog ? "当前选为 Local 本地模式。点击左下角模型按钮切换 Ion Agent 即可开始对话。" : "当前是本地检索。开启 OpenAI 对话后，Ion 可以接着当前内容与你聊。"}); return;
      }
      const date = localDay(new Date());
      const {search:response, intent} = mode !== "local"
        ? (activeModelId ? await runReadingAgent(query,date,token.signal,activeModelId) : await runReadingAgent(query,date,token.signal))
        : {search:await searchReadingLibrary(query,date,token.signal),intent:null};
      if (token.signal.aborted) return;
      if (response.status === "not_found" || !response.candidates.length) {
        const answer = response.message || "本地阅读库里没有匹配的文章。可以换一个标题词或来源再找。";
        if (mode !== "openai") {
          onChoices({turns:[...turns,{question:query,answer}]}); onDraft("");
        } else setResult({kind:"message",text:answer});
      } else if (intent) {
        applyIntent(response.candidates[0],intent,mode,query);
      } else if (mode === "local" && response.status === "found" && response.candidates.length === 1) {
        await choose(response.candidates[0],token,mode,query);
      } else {
        const message = response.message || `找到 ${response.candidates.length} 个可能的版本，你指的是哪一个？`;
        onChoices({list:{hits:response.candidates,query,message,mode},
          turns:mode !== "openai" ? [...turns,{question:query,answer:message}] : turns});
      }
    } catch (error) {
      if (token.signal.aborted) return;
      if (mode === "openai" && error instanceof Error && "status" in error && error.status === 403 && error.message === "private_source_external_blocked") {
        setResult({kind:"error",text:"当前材料属于本地私有恢复记录（仅本地），已按隐私边界拦截外发至外部模型 API。可切回 Local 本地模式继续检索或查看目录。"});
      } else if (mode === "openai" && error instanceof Error && "status" in error && (error.status === 503 || error.status === 502)) {
        if (error.message === "reading_agent_disabled") setAgentDisabled(true);
        else {
          const reasons: Record<string,string> = {
            reading_agent_budget_unavailable:"项目预算未获放行。请先核对累计费用和剩余额度。",
            reading_agent_price_unreviewed:"模型价格需要重新核对，付费检索已暂停。",
            reading_agent_unverified_response:"未取得可核验的模型回执，没有切换文章。请先核对本次用量。",
          };
          setResult({kind:"error",text:(reasons[error.message] ?? "OpenAI 检索暂不可用。") + "你仍可切换到本地检索。"});
        }
      } else if (mode === "ollama" && error instanceof Error && error.message === "reading_ollama_unavailable") {
        setResult({kind:"error",text:"本机模型没有返回可用结果。可以重试，或切换到本地检索。"});
      } else reportError(error,token);
    }
    finally { if (!token.signal.aborted) setPhase(null); }
  }
  function clearRequest() {
    pending.current?.abort(); setPhase(null); setResult(undefined); onClear(); onChoices({turns});
  }
  function cancel() {
    clearRequest();
    setResult({kind:"message",text:phase?.kind === "open" ? "已取消打开，仍停留在当前文章。" : "已取消本次查找。"});
    field.current?.focus({preventScroll:true});
  }
  const deciding = !phase && choices?.list?.query === query && choices.list.mode === mode ? choices.list : undefined;
  const articleScope = activeRef;
  const notice = unavailable ? {kind:"error",text:"服务器未启用 OpenAI 检索。要继续查找，请切换到本地检索。"} : result;
  const candidateTurn = deciding && deciding.mode !== "openai" && last !== arrival && last?.question === deciding.query ? last : undefined;
  const currentReceipt = !notice && !phase;
  const candidates = deciding && <div className="ion-choices" data-testid={notice || opened ? undefined : "stream-recall-response"}>
        <div className="ion-choice-head"><p role="status">{deciding.message}</p>
          <button type="button" onClick={cancel} title="取消选择" aria-label="取消选择"><X size={16} aria-hidden="true"/></button></div>
        <ul>{deciding.hits.map(hit => <li key={JSON.stringify([hit.itemId,hit.versionId])}>
          <button type="button" title={hit.title + "（" + hit.versionId + "）"} data-testid="stream-recall-choice" onClick={() => void choose(hit,begin(),deciding.mode,`打开《${hit.title}》`,deciding)}>
            <strong>{hit.title}</strong><ArrowRight size={15} aria-hidden="true"/><span>{[hit.publisher,publicationDay(hit.publishedAt)].filter(Boolean).join(" · ")} · <code>{hit.versionId.length > 18 ? "…" + hit.versionId.slice(-8) : hit.versionId}</code></span>
          </button>
          <details><summary>匹配依据与版本</summary>{hit.reason && <p>{hit.reason}</p>}<code>{hit.versionId}</code></details></li>)}</ul>
      </div>;
  return <div className="colleague-recall">
    <section className="ion-transcript" data-testid="ion-transcript" aria-label="与 Ion 的对话" tabIndex={0} ref={transcript}>
      <div className="ion-transcript-inner">
        {turns.map((turn,index) => {
          const newest = index === turns.length - 1 && !phase;
          const current = newest && !notice && !opened && !deciding;
          return <div className="ion-turn" key={index} ref={newest ? newestTurn : undefined}>
            <p className="recall-question">{turn.question}</p>
            {opened && turn === arrival ? <ReadingReply opened={opened} profile={profile} onJump={onJump} current={currentReceipt}/>
              : turn === candidateTurn && newest ? candidates
              : <div className="recall-answer" data-testid={current ? "stream-recall-response" : undefined} role={current ? "status" : undefined}>
                <TurnAnswer turn={turn} current={current} onJump={onJump} onOpenProfile={onOpenProfile}/>
              </div>}
          </div>;
        })}
        {opened && !arrival && <ReadingReply opened={opened} profile={profile} onJump={onJump} current={currentReceipt}/>}
        {synthesis && <div className="ion-turn" ref={synthesisTurn} data-testid="ion-synthesis">
          <p className="recall-question">{synthesis.question}</p>
          <div className="recall-answer">
            <strong>跨文章综合</strong>
            {synthesis.result.claims.map(claim => <section key={claim.kind} className="ion-synthesis-claim" aria-label={synthesisLabels[claim.kind]}>
              <div className="rs-reply-meta">{synthesisLabels[claim.kind]}</div>
              <p>{claim.text}</p>
              {claim.citations.map(citation => <button key={citation.source} type="button" className="rs-example"
                onClick={() => onJump(citation.itemId,citation.sectionId,citation.versionId,citation.quote)}>
                {citation.source === "report" ? "报道原文" : "论文原文"}<ArrowRight size={15} aria-hidden="true"/>
              </button>)}
            </section>)}
            <p className="rs-reply-meta">报道引用论文，不能算作独立复现。{synthesis.result.modelLabel ? ` · ${synthesis.result.modelLabel}` : ""}</p>
            <ToolTraceDisclosure trace={synthesis.result.toolTrace} />
          </div>
        </div>}
        {conversation?.map(({question,reply,title},index) => <div className="ion-turn" key={index}
          ref={index === conversation.length - 1 ? conversationTurn : undefined}>
          <p className="recall-question">{question}</p>
          <div className="recall-answer" role={index === conversation.length - 1 ? "status" : undefined}>
            <div className="rs-reply-meta">{reply.modelLabel ?? (reply.kind === "grounded"
              ? reply.documentKind === "idea" ? "OpenAI · 编辑假设" : "OpenAI · 当前资料"
              : "OpenAI · 对话")}{title && reply.kind !== "reply" ? " · " + title : ""}</div>
            <p>{reply.answer}</p>
            {reply.citation && reply.active && <button type="button" className="rs-example" onClick={() => {
              const {active,citation} = reply;
              if (active && citation) onJump(active.itemId,citation.sectionId,active.versionId,citation.quote);
            }}>查看依据<ArrowRight size={15} aria-hidden="true"/></button>}
            <ToolTraceDisclosure trace={reply.toolTrace} />
          </div>
        </div>)}
        {phase && <div className="ion-turn" ref={newestTurn}>
          <p className="recall-question">{phase.question}</p>
          <p className="ion-update" data-testid="stream-recall-response" role="status">
            {phase.kind === "conversation" ? "Ion 正在回复…" : phase.kind === "synthesis" ? "正在对照两份原文…"
              : phase.kind === "open" ? "正在打开这个版本…" : phase.kind === "article" ? "正在查看当前版本…" : "正在查找…"}
          </p>
        </div>}
        {notice && <p className="ion-update" data-testid="stream-recall-response" role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</p>}
        {deciding && !candidateTurn && <div className="ion-turn">
          {!opened && <p className="recall-question">{deciding.query}</p>}{candidates}
        </div>}
      </div>
    </section>
    <form role="search" aria-label="查找阅读库文章" className="ion-compose"
      onKeyDown={e => {
        if (popover && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
          const buttons = Array.from(popoverPanel.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []);
          if (buttons.length && !(e.target instanceof HTMLSelectElement)) {
            e.preventDefault();
            const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
            const next = index < 0 ? (e.key === "ArrowDown" ? 0 : buttons.length-1) :
              (index + (e.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length;
            buttons[next].focus(); return;
          }
        }
        if (e.key === "Escape" && popover) {e.preventDefault(); e.stopPropagation(); closePopover();}
      }} onSubmit={e => {e.preventDefault(); void submit();}}>
      <input type="file" ref={fileInput} accept={fileAccept} multiple hidden aria-label="选择本机文本文件"
        onChange={event => void attachFiles(event.currentTarget.files)}/>
      <input type="file" ref={folderInput} {...{webkitdirectory:""}} multiple hidden aria-label="选择本机文件夹"
        onChange={event => void attachFiles(event.currentTarget.files)}/>
      {(popover === "catalog" || popover === "mentions") && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover" role="dialog" aria-label={popover === "mentions" ? "提及资料" : "Local catalog"}>
        <div className="ion-choice-head"><strong>{popover === "mentions" ? "提及资料" : "本地阅读库"}</strong>
          <button type="button" title="Close catalog" aria-label="Close catalog" onClick={closePopover}><X size={16} aria-hidden="true"/></button>
        </div>
        <input ref={catalogInput} type="text" aria-label="Search local content" placeholder="搜索标题、作者或正文"
          value={catalogQuery} onChange={e => setCatalogQuery(e.target.value)}
          onKeyDown={e => {if (e.key === "Enter") e.preventDefault();}}/>
        <ul className="ion-catalog-items">{catalogItems.map(item => <li key={JSON.stringify([item.id,item.versionId])}>
          <button type="button" data-testid="recall-catalog-item" title={`${item.title} (${item.versionId})`} onClick={() => {
            setPopover(null); field.current?.focus({preventScroll:true});
            if (popover === "mentions") { setMention(item); return; }
            const hit: ReadingSearchHit = {itemId:item.id,versionId:item.versionId,title:item.title,publisher:item.publisher,
              publishedAt:item.publishedAt,reason:"Selected from the local catalog.",excerpt:""};
            void choose(hit,begin(),"local",`打开《${item.title}》`,undefined,true);
          }}><strong>{item.title}</strong><span>{item.publisher}{item.publishedAt ? ` · ${item.publishedAt.slice(0,10)}` : ""}</span></button>
        </li>)}</ul>
        {!catalogItems.length && <p role="status">{!library ? "Local catalog is not available." : !library.length ? "No stored articles." : "No matching articles."}</p>}
      </div>}
      {popover === "voice" && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover" role="dialog" aria-label="Browser dictation" aria-describedby={`${popoverId}-consent`}>
        <strong>Browser dictation</strong>
        <p id={`${popoverId}-consent`}>Your browser may send audio to an external speech service for processing. Allow browser dictation for this session?</p>
        <div className="ion-consent-actions">
          <button type="button" onClick={closePopover}>Not now</button>
          <button type="button" ref={consentButton} onClick={() => {setPopover(null); voice.start(); field.current?.focus({preventScroll:true});}}>Agree and start</button>
        </div>
      </div>}
      {(popover === "browser" || popover === "drive") && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover ion-context-picker" role="dialog" aria-label={popover === "browser" ? "添加网页" : "Drive 同步文件"}>
        {popover === "browser" ? <BrowserContextPicker onClose={closePopover} onAdd={source => {
          const previous = files.filter(f => f.url !== source.url);
          if (previous.length >= fileLimit) {
            setPopover(null); setResult({kind:"error",text:`上下文最多 ${fileLimit} 项，请先移除一项。`}); return;
          }
          setFiles([...previous,source]); setResult(undefined); setPopover(null); field.current?.focus({preventScroll:true});
        }}/> : <DriveContextPicker onClose={closePopover} onPick={() => {setPopover(null);fileInput.current?.click();}}/>}
      </div>}
      {popover === "usage" && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover ion-context-picker" role="dialog" aria-label="项目用量"><BudgetUsage onClose={closePopover}/></div>}
      {popover === "transfer" && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover ion-transfer" role="dialog" aria-label="模型数据范围">
        <div className="ion-choice-head"><strong>模型数据范围</strong><button type="button" title="关闭" aria-label="关闭" onClick={closePopover}><X size={14}/></button></div>
        <p id="rs-transfer-notice">使用 OpenAI 时，查询、同一版本的近期对话与公开试用资料摘录可能发送给 OpenAI 并产生费用。所选本机文件仅在浏览器中检索。</p>
      </div>}
      {popover === "models" && hasModelCatalog && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover ion-model-menu" role="dialog" aria-label="选择 Agent 模型">
        <div className="ion-choice-head"><strong>模型</strong>
          <button type="button" title="关闭" aria-label="关闭" onClick={closePopover}><X size={15} aria-hidden="true"/></button>
        </div>
        <ul className="ion-model-list">{agentModels!.map(opt => {
          const isActive = files.length ? opt.mode === "local" : opt.id === activeModel?.id;
          return <li key={opt.id}>
            <button
              type="button"
              className="ion-model-option"
              data-testid={`ion-model-${opt.id}`}
              aria-pressed={isActive}
              title={files.length && opt.mode !== "local" ? "本机附件仅在本地处理" : opt.description}
              disabled={!opt.available || !!phase || dictating || (files.length > 0 && opt.mode !== "local")}
              onClick={() => {
                clearRequest();
                onSelectedModel?.(opt.id);
                onCloudSelected?.(opt.mode === "openai");
                setPopover(null);
                field.current?.focus({preventScroll:true});
              }}
            >
              <span className="ion-model-option-head">
                {opt.mode === "local" ? <Library size={16} aria-hidden="true"/> : <Sparkles className="ion-spark" size={16} aria-hidden="true"/>}
                <strong>{opt.label}</strong>
                <code>{opt.badge}</code>
                {!opt.available && <small>未配置</small>}
                {isActive && <Check size={14} aria-hidden="true" className="ion-model-check" />}
              </span>

            </button>
          </li>;
        })}</ul>
        <button type="button" className="ion-menu-detail" onClick={() => setPopover("usage")}><Gauge size={14}/>查看项目用量<ArrowRight size={13}/></button>
        {agentModels!.some(opt => opt.mode === "openai") && <button type="button" className="ion-menu-detail" onClick={() => setPopover("transfer")}><Wrench size={14}/>模型数据范围<ArrowRight size={13}/></button>}
      </div>}
      {!hasModelCatalog && canConverse && !files.length && <button type="button" className="ion-conversation-toggle" aria-pressed={mode === "openai"}
        onClick={() => {clearRequest(); onCloudSelected?.(mode !== "openai"); field.current?.focus();}}>
        <MessageCircle size={15} aria-hidden="true"/>{mode === "openai" ? "OpenAI 对话已开启" : "开启 OpenAI 对话"}
      </button>}
      <div className="ion-input-row">
        {(files.length > 0 || mention) && <div className="ion-attached" aria-label="已选上下文">
          {mention && <button type="button" title={mention.title + " · " + mention.versionId} aria-label={"移除提及 "+mention.title} onClick={() => setMention(undefined)}><AtSign size={13}/><span>{mention.title}</span><X size={12}/></button>}
          {files.map(f => <span className="ion-file-chip" key={f.name}>{f.url && <a href={f.url} target="_blank" rel="noreferrer" title={f.url} aria-label={"打开网页 "+f.name}><Globe size={13}/></a>}<button type="button" title={f.name} aria-label={"移除附件 "+f.name} disabled={loadingFiles}
            onClick={() => setFiles(previous => previous.filter(other => other.name !== f.name))}>{!f.url && <FileText size={13}/>}<span>{f.name}</span><X size={12}/></button></span>)}
        </div>}
        <label className="ion-input-label" htmlFor="rs-recall-input">Ask anything</label>
        <textarea id="rs-recall-input" role="searchbox" ref={bindField} rows={1} enterKeyHint="send"
          aria-invalid={tooLong || undefined} aria-describedby={tooLong ? "rs-query-limit" : undefined}
          placeholder={files.length ? "在本机附件中查找…" : "Ask anything, @ to mention, / for actions"} value={draft} onChange={e => {
            if (phase) clearRequest();
            else if (result) setResult(undefined);
            const value = e.target.value;
            const previous = latestDraft.current;
            const caret = e.target.selectionStart;
            const trigger = value[caret - 1];
            const native = e.nativeEvent as InputEvent;
            if (!native.isComposing && !native.inputType?.startsWith("insertFrom") &&
                value.length === previous.length + 1 && (trigger === "@" || trigger === "/") &&
                (caret === 1 || /\s/.test(value[caret - 2]))) {
              const rest = value.slice(0,caret-1) + value.slice(caret);
              latestDraft.current = rest; onDraft(rest); setCatalogQuery("");
              showMenu(trigger === "@" ? "mentions" : "actions",field.current);
              return;
            }
            latestDraft.current = value; onDraft(value);
          }} onKeyDown={e => {
            if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return;
            e.preventDefault();
            if (!e.repeat) void submit();
          }}/>
        <div className="ion-compose-left">
          <button type="button" ref={plusButton} className="ion-compose-tool" title="Composer options" aria-label="Composer options"
            aria-haspopup="dialog" aria-expanded={popover === "options"} aria-controls={popover === "options" ? popoverId : undefined}
            onClick={() => showMenu(popover === "options" ? null : "options",plusButton.current)}><Plus size={19} aria-hidden="true"/></button>
          {hasModelCatalog && activeModel && <button
            type="button"
            ref={modelButton}
            className="ion-model-trigger"
            data-testid="ion-model-trigger"
            data-cloud={mode === "openai"}
            title={files.length ? "本机附件仅在浏览器中检索" : `当前 Agent：${activeModel.label}（${activeModel.badge}）`}
            aria-label={`选择 Agent 模型：当前 ${files.length ? "Local" : activeModel.label}`}
            aria-haspopup="dialog"
            aria-expanded={popover === "models"}
            aria-controls={popover === "models" ? popoverId : undefined}
            onClick={() => showMenu(popover === "models" ? null : "models",modelButton.current)}
          >
            <Sparkles className="ion-spark" size={15} aria-hidden="true" />
            <span>{files.length ? "Local" : activeModel.label}</span>
            <ChevronDown size={12} aria-hidden="true" />
          </button>}

        </div>
        <div className="ion-compose-actions">
          {!dictating && <button type="button" className="ion-compose-tool" ref={toolbarMic} aria-label="Dictate"
            aria-haspopup="dialog" aria-expanded={popover === "voice"} disabled={!voice.supported || !!phase}
            title={voice.supported ? "Dictate" : "Browser dictation is not supported in this browser."}
            onClick={() => showMenu(popover === "voice" ? null : "voice",toolbarMic.current)}><Mic size={17}/></button>}
          {dictating && <button type="button" className="ion-compose-tool" title="Stop dictation" aria-label="Stop dictation"
            disabled={voice.state === "stopping"} onClick={() => {voice.stop(); field.current?.focus({preventScroll:true});}}>
            <Square size={15} aria-hidden="true"/>
          </button>}
          <button type={phase ? "button" : "submit"} className="ion-send"
            title={phase ? "Stop" : "Send"} aria-label={phase ? "Stop" : "Send"}
            data-testid="stream-recall-submit" disabled={!phase && (!query || tooLong || unavailable || dictating || loadingFiles)}
            onClick={e => { if (phase) {e.preventDefault(); cancel();} }}>
            {phase ? <Square size={14} fill="currentColor" aria-hidden="true"/> : <ArrowUp size={20} aria-hidden="true"/>}
          </button>
        </div>
      </div>
      {popover === "options" && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover ion-options" role="dialog" aria-label="Composer options">
        <strong className="ion-menu-heading">添加上下文</strong>
        <button type="button" className="ion-option-button" title="在本机查阅 Markdown、TXT 等文本文件" disabled={!!phase || loadingFiles} onClick={() => {setPopover(null); fileInput.current?.click();}}><Paperclip size={16}/>文件</button>
        <button type="button" className="ion-option-button" title="选取文件夹中的非隐藏文本文件，最多 16 个" disabled={!!phase || loadingFiles} onClick={() => {setPopover(null); folderInput.current?.click();}}><FolderOpen size={16}/>文件夹</button>
        <button type="button" className="ion-option-button" disabled={!!phase || dictating} onClick={() => {setCatalogQuery("");setPopover("mentions");}}><AtSign size={16}/>提及资料<kbd>@</kbd></button>
        <button type="button" className="ion-option-button" disabled={dictating} onClick={() => setPopover("actions")}><Slash size={16}/>操作<kbd>/</kbd></button>
        <button type="button" className="ion-option-button" disabled={!!phase || loadingFiles} onClick={() => setPopover("browser")}><Globe size={16}/>Browser · 网页</button>
        <button type="button" className="ion-option-button" disabled={!!phase || loadingFiles} onClick={() => setPopover("drive")}><HardDrive size={16}/>Drive · 同步文件</button>
        <button type="button" className="ion-option-button ion-browse" disabled={!!phase || dictating} aria-label="Browse local catalog" onClick={() => {setCatalogQuery("");setPopover("catalog");}}><Library size={16}/>浏览阅读库</button>
      </div>}
      {popover === "actions" && <div id={popoverId} ref={popoverPanel} className="ion-compose-popover ion-options" role="dialog" aria-label="操作">
        <strong className="ion-menu-heading">操作</strong>
        {articleScope && !files.length && <button type="button" className="ion-outline-shortcut ion-option-button" disabled={!!phase || dictating}
          onClick={() => { field.current?.focus({preventScroll:true}); void submit("这篇文章有哪些章节？"); }}>
          <ListTree size={17} aria-hidden="true"/>本文目录
        </button>}
        {mode === "openai" && articleScope && (!mention || mention.id === readerRef?.itemId && mention.versionId === readerRef?.versionId) && hasSynthesisLink && <button type="button" className="ion-option-button" disabled={!!phase || dictating}
          onClick={() => {onDraft("综合这篇报道和它引用的论文：各自提供了什么？放在一起能看出什么？"); setPopover(null); field.current?.focus();}}>
          <GitCompareArrows size={17} aria-hidden="true"/>跨文章综合
        </button>}
        <label className="ion-select">回复方式
          <span>
            <select aria-label="回复方式" data-testid="stream-recall-profile" value={profile}
              onChange={e => {onProfile(e.target.value as ReadingProfileId); closePopover();}}>
              {readingProfiles.map(p => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select><ChevronDown size={12} aria-hidden="true"/>
          </span>
        </label>
        {!hasModelCatalog && provider && <label className="ion-select">检索模式
          <span>
            <select aria-label="检索模式" value={mode} disabled={!!files.length} aria-describedby={mode === "openai" ? "rs-cloud-disclosure" : undefined}
              onChange={e => {clearRequest(); setMode(e.target.value as Mode); onCloudSelected?.(e.target.value === "openai"); closePopover();}}>
              <option value="local">本地检索</option>
              <option value={provider}>{provider === "ollama" ? "本机模型 · Ollama" : "OpenAI 辅助检索"}</option>
            </select><ChevronDown size={12} aria-hidden="true"/>
          </span>
        </label>}
      </div>}
      {loadingFiles && <p role="status">正在读取本机文本…</p>}
      {dictating && <p role="status">{voice.state === "starting" ? "Starting microphone..." : voice.state === "stopping" ? "Finishing dictation..." : "Listening..."}</p>}
      {voice.error && <p role="alert">{voice.error}</p>}
      {tooLong && <p id="rs-query-limit" role="alert">查找最多 {queryLimit} 字。请缩短要找的片段。</p>}
      {mode === "openai" && <button type="button" id="rs-cloud-disclosure" className="ion-cloud-disclosure" aria-controls={popover === "transfer" ? popoverId : undefined}
        aria-expanded={popover === "transfer"} onClick={event => showMenu(popover === "transfer" ? null : "transfer",event.currentTarget)}>OpenAI · 公开资料可能外发并计费</button>}
    </form>
  </div>;
}
