"""Read-only lexical retrieval over one validated, version-bound Reader edition."""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field, field_validator


class StreamSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=512)
    referenceDate: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
                                      description="Caller-local civil day for relative phrases; not a timezone or timestamp.")

    @field_validator("referenceDate")
    @classmethod
    def valid_day(cls, value):
        if value is not None:
            date.fromisoformat(value)
        return value


class StreamCandidate(BaseModel):
    itemId: str
    versionId: str
    title: str
    publisher: str
    reason: str
    excerpt: str
    publishedAt: str | None


class StreamSearchResult(BaseModel):
    status: Literal["found", "ambiguous", "not_found"]
    candidates: list[StreamCandidate]
    reasonCode: Literal["matched", "no_match", "insufficient_terms", "multiple_matches", "date_only",
                        "date_conflict", "date_unverified", "partial_match", "spelling_suggestion", "weak_match",
                        "confirmation_required"]
    message: str


# Field weights are relative frequencies *before* BM25 saturation. Keep publisher/title
# distinct from body mentions; page order, publication recency and private state are not priors.
WEIGHTS = {"title": 6, "publisher": 4, "author": 3, "heading": 2, "body": 1}
LABEL = {"title": "标题", "publisher": "发布方", "author": "作者", "heading": "小标题", "body": "正文"}
IDENTITY = ("title", "publisher", "author")
HAN = r"[\u3400-\u9fff]"
WORDS = re.compile(HAN + r"+|(?:(?!" + HAN + r")[^\W_])+")
EN_NOISE = set(("a an the of on in at by for to with and was is that about from as it i me my please "
                "find open show search maybe possibly article articles post posts piece page paper news").split())
ZH_NOISE = re.compile("|".join(sorted(
    "帮我 给我 请问 请 打开 找一下 找找 找到 搜索 查找 找 写过 写 可能 好像 应该 那一篇 这一篇 那篇 这篇 一篇 那个 这个 "
    "文章 报道 帖子 关于 有关 读物 的 我 了".split(), key=len, reverse=True)))
WEAK = {"ai", "agent", "agents", "blog", "news", "update", "updates", "report", "文章", "论文", "报告"}
ATTRIBUTION = re.compile(r"([a-z][a-z0-9.-]*(?:[ \t]+[a-z0-9][a-z0-9.-]*)*)\s*(?:写|发布|发表|报道)")


def tokens(text):
    for match in WORDS.finditer(unicodedata.normalize("NFKC", text).casefold()):
        word = match[0]
        if re.fullmatch(HAN + "+", word) and len(word) > 1:
            yield from (word[i:i+2] for i in range(len(word) - 1))
        elif word not in EN_NOISE:
            yield word


NUMBERS = {"one": 1, "two": 2, "three": 3, "一": 1, "两": 2, "二": 2, "三": 3}
WHEN = re.compile(r"(?P<iso>(?<!\d)[0-9]{4}-[0-9]{2}-[0-9]{2}(?!\d))|"
                  r"\b(?P<en>one|two|three|[0-9]{1,3})\s+days?\s+ago\b|"
                  r"(?P<zh>[一二两三]|(?<![0-9])[0-9]{1,3})\s*天[以之]?前")
ROLES = {
    "reading": r"\b(?:saw|seen|read|viewed|browsed|opened)\b|看(?:到|过|见)|读(?:过|到)|阅读|浏览|刷到",
    "capture": r"\b(?:captured|collected|indexed|ingested)\b|抓取|采集|收录",
    "revision": r"\b(?:revised|updated|edited)\b|修订|更新",
    "publication": r"\b(?:published|posted|released)\b|发表|刊登|发布",
}


@dataclass(frozen=True)
class TimeClue:
    role: str
    day: date | None
    warning: str = ""


def query_parts(request):
    text = unicodedata.normalize("NFKC", request.query).casefold()
    attribution = ATTRIBUTION.search(WHEN.sub(" ", text))
    by = set(tokens(attribution[1])) if attribution else set()
    dates = list(WHEN.finditer(text))
    clue = None
    if dates:
        roles = [role for role, pattern in ROLES.items() if re.search(pattern, text)]
        role = roles[0] if len(roles) == 1 else "mixed" if roles else "unspecified"
        warning = {"mixed": "未能区分多个时间类型。", "reading": "没有个人阅读时间记录。",
                   "revision": "此工具不按版本修订时间筛选。"}.get(role, "")
        day = None
        if len(dates) != 1:
            warning = "未能唯一确定查询日期。"
        else:
            match = dates[0]
            try:
                if match["iso"]:
                    day = date.fromisoformat(match["iso"])
                elif request.referenceDate:
                    n = match["en"] or match["zh"]
                    days = int(n) if n.isascii() and n.isdigit() else NUMBERS[n]
                    day = date.fromisoformat(request.referenceDate) - timedelta(days=days)
                else:
                    warning = warning or "相对日期缺少本地参考日。"
            except (ValueError, OverflowError):
                warning = "日期超出有效日历范围。"
        clue = TimeClue(role, day, warning)
        text = WHEN.sub(" ", text)
        for pattern in ROLES.values():
            text = re.sub(pattern, " ", text)
    text = ATTRIBUTION.sub(r"\1 ", text)
    terms = tuple(dict.fromkeys(tokens(ZH_NOISE.sub(" ", text))))
    return terms, clue, by


def recorded_day(stamp):
    """Calendar day as written at source, never converted to a guessed client timezone."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).date()
    except ValueError:
        return None


def one_edit(a, b):
    """Exactly one insertion, deletion, replacement or adjacent transposition."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = next((i for i in range(len(a)) if a[i] != b[i]), len(a))
    if len(a) != len(b):
        return a[i:] == b[i+1:]
    return a[i+1:] == b[i+1:] or (a[i:i+2] == b[i:i+2][::-1] and a[i+2:] == b[i+2:])


def parts(item, field):
    if field in IDENTITY:
        yield item.get(field) or ""
    else:
        for s in item["sections"]:
            yield s[field]


NON_PROSE = re.compile(
    r"^(?:authors?\s*:|by\s|caption\s*:|credits?\s*:|affiliations?\s*:|figure\s+\d|"
    r"read more\b|subscribe\b|download\b|作者[:：]|图\s*\d)|\S+@\S+|\bAffiliation:", re.I)
SENTENCES = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])")


def passages(item, parser):
    """Bounded literal prose slices. No URLs, image alt text, code, bylines, or metadata fallback."""
    metadata = {item["title"].strip().casefold(), (item.get("author") or "").strip().casefold(),
                item["publisher"].strip().casefold()}
    for body in parts(item, "body"):
        blocks = parser.parse(body)
        for index, block in enumerate(blocks):
            if block.type != "paragraph_open":
                continue
            inline = blocks[index + 1]
            raw = inline.content.strip()
            if NON_PROSE.search(raw) or raw.casefold() in metadata:
                continue
            children = inline.children or []
            if all(c.type in {"text", "softbreak", "hardbreak"} for c in children):
                runs = [raw]
            elif children and children[0].type == "link_open" and children[-1].type == "link_close" and sum(
                    c.type == "link_open" for c in children) == 1:
                continue
            else:
                runs = [c.content for c in children if c.type == "text" and c.content in raw]
            for run in runs:
                for sentence in SENTENCES.split(run.strip()):
                    sentence = sentence.strip()
                    if (not sentence or sentence[0] in ",;:，；：。.、" or sentence not in body or NON_PROSE.search(sentence)
                            or sentence.casefold() in metadata or re.search(r"https?://|www\.|!\[", sentence, re.I)):
                        continue
                    while len(sentence) > 280:
                        cuts = list(re.finditer(r"\s+|[，；、]", sentence[:280]))
                        end = cuts[-1].end() if cuts else 280
                        yield sentence[:end].rstrip()
                        sentence = sentence[end:].lstrip()
                    if sentence:
                        yield sentence


@dataclass
class Document:
    item: dict
    counts: dict[str, Counter]
    lengths: dict[str, int]
    prose: list[tuple[str, frozenset[str]]]

    def excerpt(self, terms):
        # Publisher/byline matches select the item, not the sentence that best describes it.
        topics = terms - self.counts["publisher"].keys() - self.counts["author"].keys()
        def quality(passage):
            text, words = passage
            return (len(words) >= 4, text.endswith((".", "?", "!", "。", "？", "！")),
                    len(topics & words))
        return max(self.prose, key=quality)[0] if self.prose else ""


@dataclass
class Hit:
    doc: Document
    score: float
    fields: dict[str, set[str]]
    missing: set[str]
    when: bool
    date_reason: str

    @property
    def identity_terms(self):
        return set.union(*(self.fields[f] for f in IDENTITY))

    def identifying(self):
        return any(t not in WEAK and not t.isdigit() and (len(t) >= 3 or re.fullmatch(HAN + "{2}", t))
                   for t in self.identity_terms)


class StreamSearchTool:
    """A scoped callable for HTTP or an authorized product tool host; no I/O on invocation."""

    def __init__(self, items):
        self.docs = []
        self.df = Counter()
        self.vocabulary = set()
        totals = Counter()
        parser = MarkdownIt()
        for item in items:
            counts = {f: Counter(t for p in parts(item, f) for t in tokens(p)) for f in WEIGHTS if f != "body"}
            counts["body"] = Counter()
            prose = []
            for p in passages(item, parser):
                words = list(tokens(p))
                if words:
                    counts["body"].update(words)
                    if len(words) >= 2:
                        prose.append((p, frozenset(words)))
            lengths = {f: c.total() for f, c in counts.items()}
            totals.update(lengths)
            self.df.update(set().union(*counts.values()))
            self.vocabulary.update(t for f in IDENTITY for t in counts[f] if t.isascii() and t.isalpha())
            self.docs.append(Document(item, counts, lengths, prose))
        self.avg = {f: (totals[f] / len(self.docs) if totals[f] else 1) for f in WEIGHTS}

    def _spellings(self, terms):
        corrections = {}
        for t in terms:
            if t not in self.df and len(t) >= 5 and t.isascii() and t.isalpha():
                options = [v for v in self.vocabulary if one_edit(t, v)]
                if len(options) == 1:
                    corrections[t] = options[0]
        return corrections

    def _rank(self, doc, terms, clue):
        fields = {f: terms.intersection(c) for f, c in doc.counts.items()}
        matched = set.union(*fields.values())
        score = 0.0
        for t in sorted(matched):
            tf = sum(w * doc.counts[f][t] / (0.25 + 0.75 * doc.lengths[f] / self.avg[f])
                     for f, w in WEIGHTS.items())
            idf = math.log1p((len(self.docs) - self.df[t] + 0.5) / (self.df[t] + 0.5))
            score += idf * (2.2 * tf) / (1.2 + tf)
        when, reason = False, ""
        if clue:
            if clue.warning:
                reason = clue.warning
            else:
                capture = clue.role == "capture"
                stamp = doc.item.get("capturedAt" if capture else "publishedAt")
                when = recorded_day(stamp) == clue.day
                label = "采集" if capture else "发布"
                reason = f"按记录所写日历日，{label}时间：{stamp or '未知'}。"
                if clue.role == "unspecified":
                    reason += "查询未指定时间类型，发布日期仅供核对。"
        return Hit(doc, score, fields, terms - matched, when, reason)

    def search(self, request: StreamSearchRequest) -> StreamSearchResult:
        original, clue, by = query_parts(request)
        corrections = self._spellings(original)
        terms = {corrections.get(t, t) for t in original}
        strict_date = clue and not clue.warning and clue.role in {"publication", "capture"}
        hits = [self._rank(doc, terms, clue) for doc in self.docs
                if not by or any(by <= doc.counts[f].keys() for f in ("publisher", "author"))]
        lexical = [h for h in hits if h.score > 0]
        if not terms:
            eligible = [h for h in hits if h.when]
        else:
            eligible = [h for h in lexical if not strict_date or h.when]
        # Identity coverage before BM25F: repeated body mentions do not make a work *about* a name.
        eligible.sort(key=lambda h: (len(h.missing), not h.when, -len(h.identity_terms), -h.score, h.doc.item["id"]))

        def result(status, code, message, candidates=()):
            return StreamSearchResult(status=status, reasonCode=code, message=message, candidates=list(candidates))

        if not eligible:
            if clue and clue.warning and not terms:
                return result("not_found", "date_unverified", clue.warning)
            if strict_date and (lexical or not terms):
                return result("not_found", "date_conflict", "没有条目同时满足指定的日期、时间类型和关键词。")
            if terms:
                return result("not_found", "no_match", "本期没有匹配这些来源或关键词的条目。")
            return result("not_found", "insufficient_terms", "请提供标题、发布方或正文关键词。")

        top, *others = eligible
        if not terms:
            code, message = "date_only", "只有日期线索，不能确定是哪篇文章。"
        elif clue and (clue.warning or not top.when or clue.role == "unspecified"):
            code, message = "date_unverified", clue.warning or "时间类型未明确；候选仅供核对。"
        elif top.missing:
            code, message = "partial_match", "只匹配了部分线索。检索不自动翻译主题词，请核对文章。"
        elif corrections:
            code, message = "spelling_suggestion", "可能存在拼写差异，请确认候选。"
        elif not top.identifying() or (len(terms) == 1 and len(lexical) == len(self.docs) > 1 and
                                       not (top.fields["publisher"] or top.fields["author"])):
            code, message = "weak_match", "仅有正文、小标题或区分度不足的词命中，请确认候选。"
        # Within the same evidence tier, a <15% score gap is not enough to choose.
        # Equally complete metadata matches always need selection, irrespective of length/TF.
        elif any(not h.missing and len(h.identity_terms) == len(top.identity_terms) and
                 (h.score >= 0.85 * top.score or h.identity_terms == terms) for h in others):
            code, message = "multiple_matches", "多条资料有相近的关键词证据，请选择。"
        else:
            code, message = "matched", "版本绑定的资料与查询匹配。"

        candidates = []
        for h in eligible[:1] if code == "matched" else eligible:
            item = h.doc.item
            why, surfaces, explained = [], set(), set()
            for field, matched in h.fields.items():
                evidence = []
                for t in sorted(matched):
                    surfaces.add(t)
                    if t not in explained or (field in {"publisher", "author"} and t in by):
                        evidence.append(t)
                    explained.add(t)
                if evidence:
                    why.append(LABEL[field] + "命中：" + "、".join(evidence) + "。")
            if not why:
                why.append("仅日期符合。")
            if h.missing:
                missing = [t for t in original if corrections.get(t, t) in h.missing]
                for phrase in re.findall(HAN + "+", ZH_NOISE.sub(" ", request.query)):
                    pieces = set(tokens(phrase))
                    if len(pieces) > 1 and pieces.issubset(missing):
                        missing = [t for t in missing if t not in pieces] + [phrase]
                why.append("未匹配：" + "、".join(missing) + "。")
            for t, v in corrections.items():
                if v not in h.missing:
                    why.append(f"近似拼写：{t} → {v}。")
            if h.date_reason:
                why.append(h.date_reason)
            candidates.append(StreamCandidate(itemId=item["id"], versionId=item["versionId"],
                title=item["title"], publisher=item["publisher"], publishedAt=item.get("publishedAt"),
                reason="".join(why), excerpt=h.doc.excerpt(surfaces)))
        return result("found" if code == "matched" else "ambiguous", code, message, candidates)
