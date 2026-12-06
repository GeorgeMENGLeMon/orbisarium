import { workbenchCommand } from "../../api/workbench";
import type { ReadingStreamPageRef } from "./client";

export type ReadingSearchHit = ReadingStreamPageRef & {
  title: string; publisher: string; reason: string; excerpt: string; publishedAt?: string | null;
  example?: ReadingExample | null;
};
export type ReadingSearchResult = {
  status: "found" | "ambiguous" | "not_found";
  candidates: ReadingSearchHit[];
  message?: string;
};
export type ReadingOpenIntent = ReadingStreamPageRef & {
  action: "open_in_reader"; title: string; publisher: string;
  example: ReadingExample | null;
};
export type ReadingExample = {sectionId: string; quote: string};
export type ArticleOutline = {
  status: "outline"; active: ReadingStreamPageRef; title: string;
  sections: {sectionId: string; heading: string}[];
};
export type ToolReceipt = {
  tool: string;
  label: string;
  status: "ok" | "denied" | "error";
  summary: string;
  elapsedMs: number;
};
export type ArticleAnswer = {
  status: "answered" | "insufficient_evidence"; active: ReadingStreamPageRef;
  answer: string; citation: ReadingExample | null;
  modelLabel?: string | null;
  toolTrace?: ToolReceipt[];
};
export type ConversationMessage = {question: string; answer: string};
export type ConversationReply = {
  kind: "reply" | "grounded" | "insufficient_evidence";
  active: ReadingStreamPageRef | null;
  documentKind: "original" | "paper" | "report" | "idea" | null;
  answer: string;
  citation: ReadingExample | null;
  modelLabel?: string | null;
  toolTrace?: ToolReceipt[];
  prefixKey?: string | null;
};
export type SynthesisCitation = ReadingStreamPageRef & ReadingExample & {source: "report" | "paper"};
export type SynthesisClaim = {
  kind: "report_fact" | "paper_fact" | "inference";
  text: string; citations: SynthesisCitation[];
};
export type SynthesisResult = {
  status: "synthesized" | "no_link" | "insufficient_evidence";
  active: ReadingStreamPageRef; message: string; claims: SynthesisClaim[];
  modelLabel?: string | null;
  toolTrace?: ToolReceipt[];
};
type AgentResult = {search: ReadingSearchResult; intent: ReadingOpenIntent | null};

function hasVersion(ref: ReadingStreamPageRef) {
  return typeof ref?.itemId === "string" && !!ref.itemId.trim()
    && typeof ref.versionId === "string" && !!ref.versionId.trim();
}

function matchesIntent(intent: ReadingOpenIntent, ref: ReadingStreamPageRef) {
  return intent?.action === "open_in_reader" && hasVersion(ref)
    && intent.itemId === ref.itemId && intent.versionId === ref.versionId;
}

export async function runReadingAgent(query: string, referenceDate: string, signal?: AbortSignal, model?: string) {
  const body = model ? {query, referenceDate, model} : {query, referenceDate};
  const reply = await workbenchCommand<AgentResult>("/reading-stream/tools/agent", "POST", body, signal);
  const search = reply?.search, intent = reply?.intent;
  const hits = search?.candidates;
  if (!Array.isArray(hits) || !hits.every(hit => hasVersion(hit) && typeof hit.title === "string"
    && typeof hit.publisher === "string" && typeof hit.reason === "string" && typeof hit.excerpt === "string"
    && (hit.publishedAt == null || typeof hit.publishedAt === "string"))
    || (search.message !== undefined && typeof search.message !== "string"))
    throw new Error("检索结果格式不符。");

  if (search.status === "found" && hits.length === 1 && intent && matchesIntent(intent,hits[0])
    && typeof intent.title === "string" && typeof intent.publisher === "string"
    && (intent.example === null || (typeof intent.example?.sectionId === "string" && typeof intent.example.quote === "string")))
    return reply;
  if (intent === null && ((search.status === "ambiguous" && hits.length > 0)
    || (search.status === "not_found" && hits.length === 0))) return reply;
  throw new Error("检索结果与打开指令不符。");
}

/** Search can discover other local versions; neither operation grants write or browser access. */
export function searchReadingLibrary(query: string, referenceDate: string, signal?: AbortSignal) {
  return workbenchCommand<ReadingSearchResult>("/reading-stream/tools/search", "POST", {query, referenceDate}, signal);
}

export async function askReadingArticle(query: string, {itemId,versionId}: ReadingStreamPageRef, signal?: AbortSignal) {
  const reply = await workbenchCommand<ArticleOutline | {status:"not_handled"}>("/reading-stream/tools/article",
    "POST", {query,active:{itemId,versionId}}, signal);
  if (reply?.status === "not_handled") return reply;
  if (reply?.status !== "outline" || reply.active?.itemId !== itemId || reply.active?.versionId !== versionId
    || typeof reply.title !== "string" || !Array.isArray(reply.sections)
    || !reply.sections.every(s => typeof s?.sectionId === "string" && s.sectionId.trim()
      && typeof s.heading === "string" && s.heading.trim())
    || new Set(reply.sections.map(s => s.sectionId)).size !== reply.sections.length)
    throw new Error("文章目录与当前版本不符。");
  return reply;
}

export async function answerReadingArticle(query: string, {itemId,versionId}: ReadingStreamPageRef, signal?: AbortSignal, model?: string) {
  const body = model ? {query,active:{itemId,versionId},model} : {query,active:{itemId,versionId}};
  const reply = await workbenchCommand<ArticleAnswer>("/reading-stream/tools/answer",
    "POST", body, signal);
  if (reply?.active?.itemId !== itemId || reply.active.versionId !== versionId || typeof reply.answer !== "string"
      || !reply.answer.trim() || (reply.status === "answered"
        ? typeof reply.citation?.sectionId !== "string" || !reply.citation.sectionId
          || typeof reply.citation?.quote !== "string" || !reply.citation.quote
        : reply.status !== "insufficient_evidence" || reply.citation !== null))
    throw new Error("回答与当前原文版本不符。");
  return reply;
}

export async function converseWithIon(query: string, active: ReadingStreamPageRef | undefined, history: ConversationMessage[], signal?: AbortSignal, model?: string) {
  const ref = active && {itemId:active.itemId,versionId:active.versionId};
  const body = model ? {query,active:ref,history,model} : {query,active:ref,history};
  const reply = await workbenchCommand<ConversationReply>("/reading-stream/tools/converse", "POST",
    body, signal, false);
  if (!reply || (ref ? reply.active?.itemId !== ref.itemId || reply.active.versionId !== ref.versionId : reply.active !== null)
      || typeof reply.answer !== "string" || !reply.answer.trim()) throw new Error("对话结果与当前版本不符。");
  if (reply.kind === "grounded" && ref && ["original","paper","report","idea"].some(kind => kind === reply.documentKind)
      && typeof reply.citation?.sectionId === "string" && reply.citation.sectionId
      && typeof reply.citation?.quote === "string" && reply.citation.quote) return reply;
  if ((reply.kind === "reply" || reply.kind === "insufficient_evidence") && reply.citation === null) return reply;
  throw new Error("对话结果缺少可核对的原文引用。");
}

export async function synthesizeReadingSources(query: string, active: ReadingStreamPageRef, signal?: AbortSignal, model?: string) {
  const refKey = (ref: ReadingStreamPageRef) => JSON.stringify([ref.itemId,ref.versionId]);
  const body = model ? {query,active:{itemId:active.itemId,versionId:active.versionId},model} : {query,active:{itemId:active.itemId,versionId:active.versionId}};
  const reply = await workbenchCommand<SynthesisResult>("/reading-stream/tools/synthesize",
    "POST", body, signal);
  const invalid = () => new Error("综合结果与原文版本不符。");
  if (!hasVersion(reply?.active) || refKey(reply.active) !== refKey(active)
    || !Array.isArray(reply.claims) || typeof reply.message !== "string") throw invalid();
  if (reply.status === "no_link" || reply.status === "insufficient_evidence") {
    if (reply.claims.length !== 0 || !reply.message) throw invalid();
    return reply;
  }
  const [report,paper,inference] = reply.claims;
  if (reply.status !== "synthesized" || reply.claims.length !== 3 ||
      report?.kind !== "report_fact" || paper?.kind !== "paper_fact" || inference?.kind !== "inference")
    throw invalid();
  const valid = (claim: SynthesisClaim, sources: string[]) => typeof claim.text === "string" && !!claim.text.trim()
    && Array.isArray(claim.citations) && claim.citations.length === sources.length
    && claim.citations.every((c,i) => hasVersion(c) && c.source === sources[i]
      && typeof c.sectionId === "string" && c.sectionId.trim() && typeof c.quote === "string" && c.quote.trim());
  if (!valid(report,["report"]) || !valid(paper,["paper"]) || !valid(inference,["report","paper"])) throw invalid();
  const a = refKey(report.citations[0]), b = refKey(paper.citations[0]);
  if (a === b || ![a,b].includes(refKey(active)) || refKey(inference.citations[0]) !== a || refKey(inference.citations[1]) !== b)
    throw invalid();
  return reply;
}

export async function openReadingVersion({itemId, versionId}: ReadingStreamPageRef, signal?: AbortSignal) {
  const intent = await workbenchCommand<ReadingOpenIntent>("/reading-stream/tools/open", "POST", {itemId, versionId}, signal);
  if (!matchesIntent(intent,{itemId,versionId}))
    throw new Error("打开指令与所选文章版本不符。");
  return intent;
}
