"""Controlled Agent Tool Registry, Pre-Execution Harness & Fail-Closed Budget Ledger.

Directly implements the Kernel / Harness separation described in Report §3.3 (Fig 3-11),
§3.4.1 (fail-closed single-row budget ledger), and §3.5 (version-bound tool receipts):
  - Every tool call passes through deterministic whitelist & exact-version checks.
  - Paid external calls pass through a single-row SQLite fail-closed budget ledger
    (`BEGIN IMMEDIATE`, `pending=0 -> 1`, confirm on completion).
  - Every invocation emits a structured `ToolCallReceipt` recorded for auditability.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import sqlite3
import time
from typing import Any, Callable
from uuid import uuid4

from fastapi import HTTPException

from getinfo.workbench.kernel_scoring import score_stream_items
from getinfo.workbench.reading_note_tool import _excerpt
from getinfo.workbench.reading_stream import PageRef, ReadingStreamContextRequest
from getinfo.workbench.stream_tools import StreamSearchRequest


BUDGET_SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_demo_agent_budget (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    spent_micro_usd INTEGER NOT NULL DEFAULT 0 CHECK (spent_micro_usd >= 0),
    limit_micro_usd INTEGER NOT NULL DEFAULT 5000000 CHECK (limit_micro_usd > 0),
    pending INTEGER NOT NULL DEFAULT 0 CHECK (pending IN (0, 1)),
    calls INTEGER NOT NULL DEFAULT 0 CHECK (calls >= 0),
    updated_at TEXT NOT NULL
);
"""


class BudgetBlockedError(RuntimeError):
    """Raised when fail-closed budget guard blocks a paid external call."""


class FailClosedBudgetGuard:
    """Cross-platform SQLite single-row fail-closed budget ledger (Report §3.4.1)."""

    def __init__(self, db_path, *, limit_micro_usd: int = 5_000_000, call_estimate_micro_usd: int = 25_000):
        self.db_path = db_path
        self.limit_micro_usd = limit_micro_usd
        self.call_estimate_micro_usd = call_estimate_micro_usd
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.executescript(BUDGET_SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO wb_demo_agent_budget (id, spent_micro_usd, limit_micro_usd, pending, calls, updated_at) "
                "VALUES (1, 0, ?, 0, 0, ?)",
                (self.limit_micro_usd, now),
            )

    def status(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM wb_demo_agent_budget WHERE id=1").fetchone()
        return {
            "spentUsd": round(row["spent_micro_usd"] / 1_000_000, 4),
            "limitUsd": round(row["limit_micro_usd"] / 1_000_000, 4),
            "remainingUsd": round(max(0, row["limit_micro_usd"] - row["spent_micro_usd"]) / 1_000_000, 4),
            "pending": bool(row["pending"]),
            "calls": int(row["calls"]),
            "failClosedLocked": bool(row["pending"]),
        }

    def reserve(self, micro_usd: int | None = None) -> None:
        amount = self.call_estimate_micro_usd if micro_usd is None else micro_usd
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """UPDATE wb_demo_agent_budget
                   SET spent_micro_usd = spent_micro_usd + ?, pending = 1, calls = calls + 1, updated_at = ?
                   WHERE id = 1 AND pending = 0 AND spent_micro_usd + ? <= limit_micro_usd""",
                (amount, now, amount),
            )
            if cur.rowcount != 1:
                raise BudgetBlockedError("Budget limit exceeded or previous call pending reconciliation (fail-closed)")

    def confirm(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE wb_demo_agent_budget SET pending = 0, updated_at = ? WHERE id = 1",
                (now,),
            )


@dataclass(frozen=True)
class ToolSpec:
    name: str
    label: str
    description: str
    mutates_facts: bool
    requires_version_lock: bool


@dataclass
class ToolCallReceipt:
    tool: str
    label: str
    status: str  # "ok" | "denied" | "error"
    summary: str
    elapsedMs: int
    itemId: str | None = None
    versionId: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="search_local_library",
        label="本地检索",
        description="按关键词、发布方与日期线索在本地阅读库执行确定性 BM25 检索，不外发数据。",
        mutates_facts=False,
        requires_version_lock=False,
    ),
    ToolSpec(
        name="read_exact_section",
        label="版本锁定取材",
        description="按精确 (itemId, versionId, sectionId?) 只读提取原文片段；版本不一致直接拦截返回 409。",
        mutates_facts=False,
        requires_version_lock=True,
    ),
    ToolSpec(
        name="verify_quote_in_version",
        label="引文逐字验真",
        description="校验候选引文是否逐字唯一存在于授权版本的指定段落内，杜绝编造或跨版漂移。",
        mutates_facts=False,
        requires_version_lock=True,
    ),
    ToolSpec(
        name="inspect_entity_neighborhood",
        label="一跳关系邻域",
        description="沿有界一跳邻域（≤20 节点）投影知识、证据、进度或关注视角关系，显式报告截断与过滤计数。",
        mutates_facts=False,
        requires_version_lock=False,
    ),
    ToolSpec(
        name="score_signal_value",
        label="Kernel 价值打分",
        description="按来源独立性、关注匹配、边界分歧、图谱桥接与衰减代价五维计算 P(V=1|x,Q) 与热/温/冷分层。",
        mutates_facts=False,
        requires_version_lock=False,
    ),
    ToolSpec(
        name="build_dual_source_extract",
        label="双文资料笺",
        description="从两份已核对精确版本提取唯一可定位的逐字原文段落并落盘（modelUsed=false）。",
        mutates_facts=False,
        requires_version_lock=True,
    ),
)

ALL_TOOL_NAMES = frozenset(spec.name for spec in TOOL_SPECS)
SPECS_BY_NAME = {spec.name: spec for spec in TOOL_SPECS}


class AgentToolHarness:
    """Deterministic pre-execution gate, whitelist dispatcher, and receipt recorder."""

    def __init__(
        self,
        stream,
        *,
        library_provider: Callable[[], dict[str, Any]] | None = None,
        graph_provider: Callable[[], dict[str, Any]] | None = None,
        budget_guard: FailClosedBudgetGuard | None = None,
    ):
        self.stream = stream
        self._library_provider = library_provider
        self._graph_provider = graph_provider
        self.budget = budget_guard or FailClosedBudgetGuard(stream.store.db)

    def catalog(self) -> dict[str, Any]:
        return {
            "tools": [asdict(spec) for spec in TOOL_SPECS],
            "budget": self.budget.status(),
        }

    def invoke(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        allowed_tools: frozenset[str] = ALL_TOOL_NAMES,
    ) -> tuple[dict[str, Any], ToolCallReceipt]:
        t0 = time.monotonic()
        spec = SPECS_BY_NAME.get(tool_name)
        if spec is None or tool_name not in allowed_tools:
            receipt = ToolCallReceipt(
                tool=tool_name,
                label=spec.label if spec else tool_name,
                status="denied",
                summary=f"工具 `{tool_name}` 不在本次授权白名单内，已被 Harness 拦截。",
                elapsedMs=int((time.monotonic() - t0) * 1000),
            )
            raise PermissionError(receipt.summary)

        item_id = args.get("itemId")
        version_id = args.get("versionId")
        try:
            data, summary = self._dispatch(tool_name, args)
        except HTTPException as exc:
            receipt = ToolCallReceipt(
                tool=tool_name,
                label=spec.label,
                status="denied" if exc.status_code in (403, 409) else "error",
                summary=f"HTTP {exc.status_code}: {exc.detail}",
                elapsedMs=int((time.monotonic() - t0) * 1000),
                itemId=str(item_id) if item_id else None,
                versionId=str(version_id) if version_id else None,
            )
            raise
        elapsed = int((time.monotonic() - t0) * 1000)
        receipt = ToolCallReceipt(
            tool=tool_name,
            label=spec.label,
            status="ok",
            summary=summary,
            elapsedMs=elapsed,
            itemId=str(item_id) if item_id else None,
            versionId=str(version_id) if version_id else None,
        )
        return data, receipt

    def _dispatch(self, tool_name: str, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        if tool_name == "search_local_library":
            req = StreamSearchRequest(
                query=str(args.get("query") or ""),
                referenceDate=args.get("referenceDate"),
            )
            result = self.stream.search_tool.search(req)
            dumped = result.model_dump()
            return dumped, f"检索「{req.query[:24]}」命中 {len(result.candidates)} 条（{result.status}）"

        if tool_name == "read_exact_section":
            ref = PageRef(itemId=str(args["itemId"]), versionId=str(args["versionId"]))
            item = self.stream.exact_item(ref)
            section_id = args.get("sectionId")
            sections = item["sections"]
            if section_id:
                sections = [s for s in sections if s["id"] == section_id]
                if not sections:
                    raise HTTPException(404, f"Section {section_id} not found on version {ref.versionId}")
            return (
                {
                    "itemId": item["id"],
                    "versionId": item["versionId"],
                    "title": item["title"],
                    "publisher": item["publisher"],
                    "sections": sections,
                },
                f"已锁定版本 {item['versionId'][-8:]} 并读取 {len(sections)} 节原文",
            )

        if tool_name == "verify_quote_in_version":
            ref = PageRef(itemId=str(args["itemId"]), versionId=str(args["versionId"]))
            item = self.stream.exact_item(ref)
            quote = str(args.get("quote") or "").strip()
            target_sec = args.get("sectionId")
            hits = [
                s for s in item["sections"]
                if (not target_sec or s["id"] == target_sec)
                and quote
                and s["body"].count(quote) == 1
            ]
            verified = len(hits) == 1
            sec_id = hits[0]["id"] if verified else None
            return (
                {
                    "verified": verified,
                    "itemId": item["id"],
                    "versionId": item["versionId"],
                    "sectionId": sec_id,
                    "quote": quote,
                },
                f"引文逐字核验{'通过（' + sec_id + '）' if verified else '未通过（非唯一逐字命中）'}",
            )

        if tool_name == "inspect_entity_neighborhood":
            graph = self._graph_provider() if self._graph_provider else self.stream.graph
            center_id = str(args.get("centerId") or "").strip()
            perspective = str(args.get("perspective") or "all").strip()
            include_exploratory = bool(args.get("includeExploratory", True))
            nodes_by_id = {n["id"]: n for n in graph["nodes"]}
            if center_id not in nodes_by_id:
                raise HTTPException(404, f"Entity or document {center_id!r} not in local graph")
            all_incident = [
                e for e in graph["edges"]
                if e["source"] == center_id or e["target"] == center_id
            ]
            filtered_edges = []
            excluded = 0
            for e in all_incident:
                ep = e.get("epistemic", "supported")
                persps = e.get("perspectives") or ["knowledge", "evidence"]
                if not include_exploratory and ep in {"candidate", "hypothesis"}:
                    excluded += 1
                    continue
                if perspective != "all" and perspective not in persps:
                    excluded += 1
                    continue
                filtered_edges.append(e)

            neighbor_ids = []
            for e in filtered_edges:
                other = e["target"] if e["source"] == center_id else e["source"]
                if other != center_id and other not in neighbor_ids:
                    neighbor_ids.append(other)

            truncated = len(neighbor_ids) > 19
            kept_ids = [center_id, *neighbor_ids[:19]]
            kept_set = set(kept_ids)
            kept_edges = [e for e in filtered_edges if e["source"] in kept_set and e["target"] in kept_set]
            kept_nodes = [nodes_by_id[nid] for nid in kept_ids if nid in nodes_by_id]
            return (
                {
                    "centerId": center_id,
                    "perspective": perspective,
                    "maxHops": 1,
                    "nodes": kept_nodes,
                    "edges": kept_edges,
                    "excluded": excluded,
                    "truncated": truncated,
                },
                f"展开一跳邻域：{len(kept_nodes)} 节点 / {len(kept_edges)} 边（视角={perspective}，过滤 {excluded}）",
            )

        if tool_name == "score_signal_value":
            query = str(args.get("query") or "")
            lib = self._library_provider() if self._library_provider else {"profiles": [], "candidates": []}
            profiles = [*(lib.get("profiles") or []), *(lib.get("candidates") or [])]
            with self.stream.store.connection() as c:
                st = self.stream.state(c)
            report = score_stream_items(
                self.stream.items,
                self.stream.graph,
                st,
                library_profiles=profiles,
                query=query,
            )
            target_id = args.get("itemId")
            if target_id:
                row = next((r for r in report["items"] if r["itemId"] == target_id), None)
                if row is None:
                    raise HTTPException(404, f"Unknown item {target_id}")
                return row, row["summary"]
            return (
                report,
                f"Kernel 五维打分完成：Hot {report['counts']['hot']} / Warm {report['counts']['warm']} / Cold {report['counts']['cold']}",
            )

        if tool_name == "build_dual_source_extract":
            active = PageRef.model_validate(args["active"])
            other = PageRef.model_validate(args["other"])
            context = self.stream.context(ReadingStreamContextRequest(active=active, open=[other], includeOpen=True))
            if not context.open:
                raise HTTPException(422, "Choose a second distinct open version")
            excerpts = [_excerpt(self.stream.by_id[ref.itemId]) for ref in (active, other)]
            doc = {
                "id": str(uuid4()),
                "title": "资料笺：" + " / ".join(e["title"] for e in excerpts),
                "kind": "reading_extract",
                "creationMode": "local_excerpt",
                "modelUsed": False,
                "createdAt": datetime.now(timezone.utc).isoformat(),
                "excerpts": excerpts,
            }
            return doc, f"已生成双文逐字资料笺（2 份原文，modelUsed=false）"

        raise HTTPException(400, f"Unhandled tool: {tool_name}")
