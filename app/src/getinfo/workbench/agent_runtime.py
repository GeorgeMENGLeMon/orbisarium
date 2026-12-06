"""Pluggable AgentRuntime, CitationVerifier, and persistent InvestigationStore.

Architecture invariants:
- Research state belongs to Orbisarium SQLite, never to a remote model session.
- AgentRuntime is replaceable: LocalExcerptRuntime works offline with zero key;
  OpenAIAgentsApiRuntime delegates bounded multi-step reasoning to OpenAI's
  Agents API (OpenAI-Beta: agents=v1) with environment={"type": "none"} and
  deletes the ephemeral remote session after extracting results.
- CitationVerifier checks every local citation verbatim against the exact
  stored (itemId, versionId, sectionId) before saving a draft.
- All outputs are saved strictly as unreviewed drafts (never canonical facts).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx

from .agent_tools import FailClosedBudgetGuard


OPENAI_API_BASE = "https://api.openai.com/v1"
AGENTS_BETA_HEADER = "agents=v1"


@dataclass(frozen=True)
class AuthorizedSource:
    """Immutable snapshot of one user-authorized document version."""
    item_id: str
    version_id: str
    title: str
    publisher: str
    url: str | None
    sections: list[dict[str, str]]  # [{"id": "s1", "heading": "...", "body": "..."}]


@dataclass(frozen=True)
class VerifiedCitation:
    source_type: str  # "local" | "web"
    claim_kind: str   # "fact" | "inference" | "gap"
    quote: str
    item_id: str | None = None
    version_id: str | None = None
    section_id: str | None = None
    url: str | None = None
    verification: str = "unverified"  # "verified_local" | "unverified_local" | "web_unfetched"

    def to_dict(self) -> dict[str, Any]:
        return {
            "sourceType": self.source_type,
            "claimKind": self.claim_kind,
            "quote": self.quote,
            "itemId": self.item_id,
            "versionId": self.version_id,
            "sectionId": self.section_id,
            "url": self.url,
            "verification": self.verification,
        }


@dataclass
class InvestigationOutput:
    runtime_name: str
    model_used: bool
    answer_markdown: str
    raw_citations: list[dict[str, Any]] = field(default_factory=list)
    agent_id: str | None = None
    model_name: str | None = None
    remote_session_id: str | None = None
    remote_session_deleted: bool = False
    usage: dict[str, Any] | None = None


def load_local_agent_config(env_path: Path | None = None) -> dict[str, str | None]:
    """Read OPENAI_API_KEY, ORBISARIUM_AGENT_ID, and optional proxy safely.

    Reads from environment variables first, falling back to a private (0600,
    non-symlink) .env.local file when present. Never logs secret values.
    """
    values: dict[str, str] = {}
    if env_path is not None and env_path.exists():
        info = env_path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(".env.local must be a regular, non-symlink file")
        if os.name == "posix" and (info.st_uid != os.getuid() or (info.st_mode & 0o077)):
            raise ValueError(".env.local must be a private (chmod 600), non-symlink file owned by current user")
        for line in env_path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, _, v = s.removeprefix("export ").partition("=")
            values[k.strip()] = v.strip().strip('"').strip("'")

    api_key = os.environ.get("OPENAI_API_KEY") or values.get("OPENAI_API_KEY")
    agent_id = os.environ.get("ORBISARIUM_AGENT_ID") or values.get("ORBISARIUM_AGENT_ID")
    proxy_url = (
        os.environ.get("ORBISARIUM_PROXY_URL")
        or values.get("ORBISARIUM_PROXY_URL")
        or os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
    )
    return {
        "api_key": api_key or None,
        "agent_id": agent_id or None,
        "proxy_url": proxy_url or None,
    }


def extract_json_citations(markdown_text: str) -> tuple[str, list[dict[str, Any]]]:
    """Extract trailing ```json { "citations": [...] } ``` or raw JSON citations block."""
    # 1. Prefer fenced ```json ... ``` blocks (search from last block backwards)
    fenced = list(re.finditer(r"```json\s*(\{.*?\})\s*```", markdown_text, flags=re.S | re.I))
    for match in reversed(fenced):
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, dict) and isinstance(parsed.get("citations"), list):
                cleaned = (markdown_text[:match.start()] + markdown_text[match.end():]).strip()
                return cleaned, [c for c in parsed["citations"] if isinstance(c, dict)]
        except json.JSONDecodeError:
            continue
    # 2. Fallback: trailing inline JSON object containing "citations"
    tail = re.search(r'(\{\s*"citations"\s*:\s*\[.*?\]\s*\})\s*$', markdown_text, flags=re.S)
    if tail:
        try:
            parsed = json.loads(tail.group(1))
            if isinstance(parsed, dict) and isinstance(parsed.get("citations"), list):
                cleaned = markdown_text[:tail.start()].strip()
                return cleaned, [c for c in parsed["citations"] if isinstance(c, dict)]
        except json.JSONDecodeError:
            pass
    return markdown_text.strip(), []


def verify_citations(
    raw_citations: list[dict[str, Any]],
    sources: list[AuthorizedSource],
) -> list[VerifiedCitation]:
    """Verify every local citation verbatim against the exact authorized version."""
    by_key = {(s.item_id, s.version_id): s for s in sources}
    verified: list[VerifiedCitation] = []
    for raw in raw_citations:
        src_type = str(raw.get("source_type") or raw.get("sourceType") or "local").lower()
        claim_kind = str(raw.get("claim_kind") or raw.get("claimKind") or "fact").lower()
        if claim_kind not in {"fact", "inference", "gap"}:
            claim_kind = "fact"
        quote = str(raw.get("quote") or "").strip()
        item_id = raw.get("itemId") or raw.get("item_id")
        version_id = raw.get("versionId") or raw.get("version_id")
        section_id = raw.get("sectionId") or raw.get("section_id")
        url = raw.get("url")

        if src_type == "web":
            safe_url = str(url).strip() if isinstance(url, str) else None
            if safe_url:
                parsed = urlparse(safe_url)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    safe_url = None
            verified.append(
                VerifiedCitation(
                    source_type="web",
                    claim_kind=claim_kind,
                    quote=quote[:600],
                    url=safe_url,
                    verification="web_unfetched" if safe_url else "unverified_local",
                )
            )
            continue

        # Local citation: MUST match an authorized (itemId, versionId) AND exist verbatim
        source = by_key.get((str(item_id), str(version_id)))
        matched_section: str | None = None
        if source is not None and quote:
            # First check declared sectionId, then fallback to exact match in any section of THAT SAME version
            for sec in source.sections:
                if section_id and sec["id"] == section_id and quote in sec["body"]:
                    matched_section = sec["id"]
                    break
            if matched_section is None:
                for sec in source.sections:
                    if quote in sec["body"]:
                        matched_section = sec["id"]
                        break

        verified.append(
            VerifiedCitation(
                source_type="local",
                claim_kind=claim_kind,
                quote=quote[:600],
                item_id=str(item_id) if item_id else None,
                version_id=str(version_id) if version_id else None,
                section_id=matched_section or (str(section_id) if section_id else None),
                url=source.url if source else None,
                verification="verified_local" if matched_section is not None else "unverified_local",
            )
        )
    return verified


class AgentRuntime(ABC):
    name: str

    @abstractmethod
    def run_investigation(
        self,
        question: str,
        sources: list[AuthorizedSource],
    ) -> InvestigationOutput:
        """Execute one bounded investigation turn over authorized sources."""


class LocalExcerptRuntime(AgentRuntime):
    """Zero-key, offline deterministic runtime that produces verifiable verbatim extracts."""

    name = "local_excerpt"

    def run_investigation(
        self,
        question: str,
        sources: list[AuthorizedSource],
    ) -> InvestigationOutput:
        lines = [
            "### 本地原文摘录（未调用外部模型）",
            "",
            f"- **调查问题**：{question}",
            f"- **已授权材料**：{len(sources)} 份（版本已锁定，未发生外部网络请求）",
            "",
        ]
        citations: list[dict[str, Any]] = []
        for idx, src in enumerate(sources, 1):
            chosen_sec = src.sections[0] if src.sections else {"id": "s1", "heading": "正文", "body": ""}
            # Pick first non-empty paragraph line up to 240 chars verbatim
            body = chosen_sec["body"]
            quote = ""
            for para in body.split("\n\n"):
                cleaned = para.strip()
                if cleaned and not cleaned.startswith("#") and len(cleaned) >= 12:
                    quote = cleaned[:240]
                    break
            if not quote:
                quote = body.strip()[:240]
            lines.append(f"**来源 {idx}｜{src.title}**（`{src.version_id}` · {src.publisher}）")
            lines.append(f"> {quote}")
            lines.append("")
            citations.append({
                "source_type": "local",
                "claim_kind": "fact",
                "itemId": src.item_id,
                "versionId": src.version_id,
                "sectionId": chosen_sec["id"],
                "quote": quote,
                "url": None,
            })
        lines.extend([
            "### 边界与下一步",
            "- 本结果为离线确定性原文摘录（`modelUsed=false`），仅用于保留可回跳出处，不代表模型已完成跨文分析。",
            "- 若需跨文核查适用条件、反例与缺口，请勾选「允许外发至 OpenAI Agents API」并配置限额密钥后再次运行。",
        ])
        return InvestigationOutput(
            runtime_name=self.name,
            model_used=False,
            answer_markdown="\n".join(lines),
            raw_citations=citations,
        )


def compose_prefixed_prompt(
    *,
    l0_protocol: str,
    l1_sources: list[dict[str, Any]],
    l2_dynamic: dict[str, Any],
    scope: str = "public_demo",
) -> tuple[str, str]:
    """Compose a stable [L0 + L1 + L2] prompt for Prefix KV-Cache reuse (Report §3.3.3).

    - L0: fixed protocol/schema header (never contains timestamps or random ids).
    - L1: version-locked immutable source snapshots sorted lexicographically by
          `(versionId, itemId)` so multi-turn follow-ups and parallel checks share
          an identical byte prefix.
    - L2: dynamic user question and recent conversation history at the tail.
    Returns `(prompt_text, prefix_fingerprint)`.
    """
    ordered_l1 = sorted(
        l1_sources,
        key=lambda row: (str(row.get("versionId") or ""), str(row.get("itemId") or "")),
    )
    prefix_key_payload = json.dumps(
        {"scope": scope, "versions": [(r.get("versionId"), r.get("itemId")) for r in ordered_l1]},
        separators=(",", ":"),
        ensure_ascii=False,
    )
    fingerprint = hashlib.sha256(prefix_key_payload.encode("utf-8")).hexdigest()[:16]
    l0_block = l0_protocol.strip()
    l1_block = json.dumps({"authorized_sources": ordered_l1}, ensure_ascii=False, sort_keys=True)
    l2_block = json.dumps(l2_dynamic, ensure_ascii=False)
    prompt = f"[L0:PROTOCOL]\n{l0_block}\n\n[L1:VERSION_LOCKED_EVIDENCE]\n{l1_block}\n\n[L2:TURN_INPUT]\n{l2_block}"
    return prompt, fingerprint


AGENT_MODEL_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "id": "local",
        "label": "Local",
        "badge": "离线零密钥",
        "mode": "local",
        "model": None,
        "useSavedAgent": False,
        "description": "本机确定性检索、目录、资料笺与一跳图谱，不产生外部费用。",
    },
    {
        "id": "ion-fast",
        "label": "Ion · Fast",
        "badge": "gpt-6-luna",
        "mode": "openai",
        "model": "gpt-6-luna",
        "useSavedAgent": False,
        "description": "轻量高速 Agents API 内联会话，适合高频核对与低成本试用。",
    },
    {
        "id": "ion-sol",
        "label": "Ion · Sol",
        "badge": "gpt-6.2-sol",
        "mode": "openai",
        "model": "gpt-6.2-sol",
        "useSavedAgent": False,
        "description": "主力均衡 Agents API 内联会话，兼顾单文核验与跨文章综合。",
    },
    {
        "id": "ion-astra",
        "label": "Ion · Astra",
        "badge": "gpt-6.2-astra",
        "mode": "openai",
        "model": "gpt-6.2-astra",
        "useSavedAgent": False,
        "description": "深度推理 Agents API 内联会话，适合复杂反例排查与口径拆解。",
    },
    {
        "id": "verifier-agent",
        "label": "Verifier Agent",
        "badge": "Saved Agent",
        "mode": "openai",
        "model": "gpt-6.2-sol",
        "useSavedAgent": True,
        "description": "调用 OpenAI Platform 已保存的 Research Evidence Verifier 进行四段式证据核查。",
    },
)


def build_agent_model_catalog(runtime: OpenAIAgentsApiRuntime | None) -> list[dict[str, Any]]:
    has_ext = runtime is not None
    has_saved = runtime is not None and bool(runtime.agent_id)
    rows: list[dict[str, Any]] = []
    for entry in AGENT_MODEL_PROFILES:
        if entry["mode"] == "local":
            available = True
        elif entry["useSavedAgent"]:
            available = has_saved
        else:
            available = has_ext
        row = {
            "id": entry["id"],
            "label": entry["label"],
            "badge": (runtime.agent_id[:14] + "…" if entry["useSavedAgent"] and has_saved and runtime.agent_id else entry["badge"]),
            "mode": entry["mode"],
            "model": entry["model"],
            "available": available,
            "description": entry["description"],
        }
        rows.append(row)
    return rows


def resolve_agent_profile(profile_id: str | None, runtime: OpenAIAgentsApiRuntime | None) -> dict[str, Any]:
    by_id = {entry["id"]: entry for entry in AGENT_MODEL_PROFILES}
    chosen = by_id.get((profile_id or "").strip())
    if chosen is None or chosen["mode"] != "openai":
        return by_id["ion-sol"]
    if chosen["useSavedAgent"] and (runtime is None or not runtime.agent_id):
        return by_id["ion-sol"]
    return chosen


class OpenAIAgentsApiRuntime(AgentRuntime):
    """Adapter for OpenAI Agents API (OpenAI-Beta: agents=v1, environment=none).

    Uses a saved agent_id (or inline fallback) to run one bounded investigation
    session, extracts the final answer + structured citations + token usage, and
    deletes the remote session so research state remains owned by Orbisarium.
    """

    name = "openai_agents_api"

    def __init__(
        self,
        *,
        api_key: str,
        agent_id: str | None = None,
        fallback_model: str = "gpt-6.2-sol",
        proxy_url: str | None = None,
        timeout_seconds: float = 90.0,
        poll_interval_seconds: float = 1.0,
        delete_session_after: bool = True,
        transport: httpx.BaseTransport | None = None,
    ):
        self._api_key = api_key
        self.agent_id = agent_id
        self.fallback_model = fallback_model
        self.proxy_url = proxy_url
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.delete_session_after = delete_session_after
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "OpenAI-Beta": AGENTS_BETA_HEADER,
            "Content-Type": "application/json",
        }

    def _build_prompt(self, question: str, sources: list[AuthorizedSource]) -> str:
        source_blocks = []
        for src in sources:
            sec_payload = [
                {"sectionId": s["id"], "heading": s["heading"], "body": s["body"][:4500]}
                for s in src.sections[:6]
            ]
            source_blocks.append({
                "itemId": src.item_id,
                "versionId": src.version_id,
                "title": src.title,
                "publisher": src.publisher,
                "url": src.url,
                "sections": sec_payload,
            })
        protocol = (
            "请用中文分四部分回答：1) 核心判断（明确边界）；2) 各原文依据；"
            "3) 联合推断与反例/缺失条件；4) 最小可证伪下一步。"
            "最后必须附一个 ```json 代码块，格式为 "
            '{"citations":[{"source_type":"local"|"web","claim_kind":"fact"|"inference"|"gap",'
            '"itemId":"...","versionId":"...","sectionId":"...","quote":"必须逐字摘自原文的连续片段","url":null|"https://..."}]}。'
        )
        prompt, _ = compose_prefixed_prompt(
            l0_protocol=protocol,
            l1_sources=source_blocks,
            l2_dynamic={"user_question": question},
        )
        return prompt

    def _client(self) -> httpx.Client:
        kwargs: dict[str, Any] = {"timeout": self.timeout_seconds}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        elif self.proxy_url:
            kwargs["proxy"] = self.proxy_url
        return httpx.Client(**kwargs)

    def _request(self, client: httpx.Client, method: str, path: str, *, json_body: dict[str, Any] | None = None) -> httpx.Response:
        # A lost create response can already represent a billable session.
        # GET and DELETE are idempotent; a POST has no provider idempotency key.
        max_attempts = 3 if method in {"GET", "DELETE"} else 1
        for attempt in range(max_attempts):
            try:
                return client.request(
                    method,
                    f"{OPENAI_API_BASE}{path}",
                    headers=self._headers(),
                    json=json_body,
                )
            except (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError) as exc:
                if attempt + 1 < max_attempts:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise RuntimeError(f"OpenAI Agents API transport failed for {method} {path}: {exc}") from exc
            except httpx.HTTPError as exc:
                raise RuntimeError(f"OpenAI Agents API HTTP error: {exc}") from exc

    def run_prompt(
        self,
        prompt_text: str,
        *,
        fallback_instructions: str | None = None,
        use_saved_agent: bool = True,
        model_override: str | None = None,
    ) -> dict[str, Any]:
        """Run one bounded OpenAI Agents API session with environment=none and auto-cleanup."""
        payload: dict[str, Any] = {
            "environment": {"type": "none"},
            "input": [
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": prompt_text}],
                }
            ],
            "stream": False,
        }
        selected_model = model_override or self.fallback_model
        if use_saved_agent and self.agent_id:
            payload["agent_id"] = self.agent_id
        else:
            payload["agent"] = {
                "model": selected_model,
                "instructions": fallback_instructions or (
                    "你是 Orbisarium 的受控研究调查助手。区分原文事实、推断与缺口，不把同源转述当独立复现。"
                    "引文必须逐字摘自输入原文并附 itemId、versionId、sectionId。"
                ),
            }

        session_id: str | None = None
        deleted = False
        with self._client() as client:
            resp = self._request(client, "POST", "/agents/sessions", json_body=payload)
            if resp.status_code not in (200, 201):
                raise RuntimeError(f"OpenAI Agents API session creation failed (HTTP {resp.status_code}): {resp.text[:300]}")
            session = resp.json()
            session_id = session.get("id")
            if not session_id:
                raise RuntimeError("OpenAI Agents API did not return a session id")

            try:
                deadline = time.monotonic() + self.timeout_seconds
                while session.get("status") in {"queued", "in_progress", "running"}:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Agents API session {session_id} timed out")
                    time.sleep(self.poll_interval_seconds)
                    poll = self._request(client, "GET", f"/agents/sessions/{session_id}")
                    if poll.status_code != 200:
                        raise RuntimeError(f"Failed to poll session {session_id} (HTTP {poll.status_code})")
                    session = poll.json()

                if session.get("status") not in {"idle", "completed"} or session.get("error"):
                    raise RuntimeError(f"Agents API session ended with status={session.get('status')}, error={session.get('error')}")

                items_resp = self._request(client, "GET", f"/agents/sessions/{session_id}/items")
                if items_resp.status_code != 200:
                    raise RuntimeError(f"Failed to fetch items for session {session_id} (HTTP {items_resp.status_code})")
                items = items_resp.json().get("data", [])

                # Prefer assistant message with phase=="final_answer", else latest assistant text
                answer_text = ""
                for item in items:
                    if item.get("type") == "message" and item.get("role") == "assistant":
                        texts = [c.get("text", "") for c in item.get("content", []) if c.get("type") == "output_text"]
                        joined = "\n".join(t for t in texts if t).strip()
                        if item.get("phase") == "final_answer" and joined:
                            answer_text = joined
                            break
                        if joined and not answer_text:
                            answer_text = joined

                model_name = (session.get("agent") or {}).get("model") or self.fallback_model
                usage = session.get("usage")
            finally:
                if self.delete_session_after and session_id:
                    try:
                        del_resp = self._request(client, "DELETE", f"/agents/sessions/{session_id}")
                        deleted = del_resp.status_code in (200, 204)
                    except Exception:
                        deleted = False

        return {
            "text": answer_text,
            "agent_id": self.agent_id,
            "model_name": model_name,
            "remote_session_id": session_id,
            "remote_session_deleted": deleted,
            "usage": usage,
        }

    def run_investigation(
        self,
        question: str,
        sources: list[AuthorizedSource],
    ) -> InvestigationOutput:
        result = self.run_prompt(self._build_prompt(question, sources))
        cleaned_md, raw_citations = extract_json_citations(result["text"])
        return InvestigationOutput(
            runtime_name=self.name,
            model_used=True,
            answer_markdown=cleaned_md,
            raw_citations=raw_citations,
            agent_id=result["agent_id"],
            model_name=result["model_name"],
            remote_session_id=result["remote_session_id"],
            remote_session_deleted=result["remote_session_deleted"],
            usage=result["usage"],
        )


INVESTIGATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_investigation_runs (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    authorized_refs_json TEXT NOT NULL,
    allow_external INTEGER NOT NULL DEFAULT 0,
    runtime_name TEXT NOT NULL,
    model_used INTEGER NOT NULL DEFAULT 0,
    agent_id TEXT,
    model_name TEXT,
    remote_session_id TEXT,
    remote_session_deleted INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    draft_status TEXT NOT NULL DEFAULT 'unreviewed_draft',
    answer_markdown TEXT NOT NULL,
    citations_json TEXT NOT NULL DEFAULT '[]',
    usage_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS wb_investigation_runs_created ON wb_investigation_runs(created_at DESC);
"""


class InvestigationService:
    """Application service owning investigation runs, citation verification, and persistence."""

    def __init__(self, db_path: Path, *, local_runtime: AgentRuntime | None = None, external_runtime: AgentRuntime | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.local_runtime = local_runtime or LocalExcerptRuntime()
        self.external_runtime = external_runtime
        with self._connect() as conn:
            conn.executescript(INVESTIGATION_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def status(self) -> dict[str, Any]:
        ext = self.external_runtime
        return {
            "localRuntime": self.local_runtime.name,
            "externalRuntime": ext.name if ext else None,
            "externalAvailable": ext is not None,
            "agentId": getattr(ext, "agent_id", None) if ext else None,
            "draftOnly": True,
        }

    def run(
        self,
        *,
        question: str,
        sources: list[AuthorizedSource],
        allow_external: bool = False,
    ) -> dict[str, Any]:
        if not question.strip():
            raise ValueError("Investigation question must not be empty")
        if not sources:
            raise ValueError("At least one authorized source version is required")

        if allow_external:
            if self.external_runtime is None:
                raise RuntimeError("External OpenAI Agents API runtime is not configured; uncheck external authorization to use local excerpt mode")
            # Same durable reservation as the portable Ion routes (same Workbench DB).
            budget = FailClosedBudgetGuard(self.db_path)
            budget.reserve()
            output = self.external_runtime.run_investigation(question.strip(), sources)
            budget.confirm()  # An exception leaves the reservation pending for reconciliation.
        else:
            output = self.local_runtime.run_investigation(question.strip(), sources)
        verified = verify_citations(output.raw_citations, sources)
        run_id = "inv_" + uuid4().hex[:16]
        now = datetime.now(timezone.utc).isoformat()
        auth_refs = [
            {"itemId": s.item_id, "versionId": s.version_id, "title": s.title, "publisher": s.publisher}
            for s in sources
        ]
        citations_dicts = [c.to_dict() for c in verified]

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT INTO wb_investigation_runs(
                    id, question, authorized_refs_json, allow_external, runtime_name,
                    model_used, agent_id, model_name, remote_session_id, remote_session_deleted,
                    status, draft_status, answer_markdown, citations_json, usage_json, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,
                    question.strip(),
                    json.dumps(auth_refs, ensure_ascii=False),
                    1 if allow_external else 0,
                    output.runtime_name,
                    1 if output.model_used else 0,
                    output.agent_id,
                    output.model_name,
                    output.remote_session_id,
                    1 if output.remote_session_deleted else 0,
                    "completed",
                    "unreviewed_draft",
                    output.answer_markdown,
                    json.dumps(citations_dicts, ensure_ascii=False),
                    json.dumps(output.usage, ensure_ascii=False) if output.usage is not None else None,
                    now,
                ),
            )
            conn.commit()
        return self.get_run(run_id)

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        citations = json.loads(row["citations_json"])
        verified_local = sum(1 for c in citations if c.get("verification") == "verified_local")
        unverified_local = sum(1 for c in citations if c.get("verification") == "unverified_local")
        web_refs = sum(1 for c in citations if c.get("sourceType") == "web")
        return {
            "id": row["id"],
            "question": row["question"],
            "authorizedSources": json.loads(row["authorized_refs_json"]),
            "allowExternal": bool(row["allow_external"]),
            "runtimeName": row["runtime_name"],
            "modelUsed": bool(row["model_used"]),
            "agentId": row["agent_id"],
            "modelName": row["model_name"],
            "remoteSessionId": row["remote_session_id"],
            "remoteSessionDeleted": bool(row["remote_session_deleted"]),
            "status": row["status"],
            "draftStatus": row["draft_status"],
            "answerMarkdown": row["answer_markdown"],
            "citations": citations,
            "citationSummary": {
                "verifiedLocal": verified_local,
                "unverifiedLocal": unverified_local,
                "webSources": web_refs,
            },
            "usage": json.loads(row["usage_json"]) if row["usage_json"] else None,
            "createdAt": row["created_at"],
        }

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM wb_investigation_runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM wb_investigation_runs WHERE id=?",
                (run_id,),
            ).fetchone()
        if row is None:
            raise KeyError(run_id)
        return self._row_to_dict(row)
