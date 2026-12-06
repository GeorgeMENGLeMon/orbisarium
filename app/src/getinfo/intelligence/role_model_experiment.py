from __future__ import annotations

import json
import http.client
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from getinfo.intelligence.ai_agents import run_ai_json_agent
from getinfo.intelligence.expert_lens import build_expert_lens_task, roles_from_expert_lens_profiles
from getinfo.utils import append_jsonl, utc_now


DEFAULT_ROLES: list[dict[str, Any]] = roles_from_expert_lens_profiles()


DEFAULT_MODEL_SPECS: list[dict[str, str]] = [
    {"id": "gemini_31_pro", "agent_id": "role_experiment_gemini_31_pro", "label": "Gemini 3.1 Pro"},
    {"id": "gemini_35_flash", "agent_id": "role_experiment_gemini_35_flash", "label": "Gemini 3.5 Flash"},
    {"id": "gemini_35_pro", "agent_id": "role_experiment_gemini_35_pro", "label": "Gemini 3.5 Pro"},
    {"id": "cpa_gpt54_high", "agent_id": "role_experiment_cpa_gpt54_high", "label": "CPA ChatGPT 5.4 High"},
    {"id": "cpa_gpt55_high", "agent_id": "role_experiment_cpa_gpt55_high", "label": "CPA ChatGPT 5.5 High"},
]


FOLLOWUP_ROUNDS: list[dict[str, str]] = [
    {
        "id": "initial",
        "focus": "Initial research analysis",
        "instruction": "Extract the core thesis, mechanisms, workflow claims, hidden assumptions, and the strongest research questions.",
    },
    {
        "id": "followup_1_connections",
        "focus": "Follow-up round 1: latent connections",
        "instruction": "Push beyond summary. Connect the article to agent workflow research, Claude Code dynamic workflows, Codex harness design, planning artifacts, memory, evaluation, and human-in-the-loop control.",
    },
    {
        "id": "followup_2_experiments",
        "focus": "Follow-up round 2: experiments",
        "instruction": "Design concrete experiments and ablations for GetInformation: data, code, metrics, expected results, failure modes, and how to falsify the claims.",
    },
    {
        "id": "followup_3_harness",
        "focus": "Follow-up round 3: harness changes",
        "instruction": "Translate the analysis into specific harness changes: shared context, worker registry, workflow plans, skills, hooks, evaluation loops, and next implementation tasks.",
    },
]


def _request_text(url: str, *, timeout: float = 20.0, headers: dict[str, str] | None = None) -> str:
    request = urllib.request.Request(url, headers=headers or {"User-Agent": "GetInformation/role-model-experiment"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def _request_json(url: str, *, timeout: float = 20.0, headers: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        payload = json.loads(_request_text(url, timeout=timeout, headers=headers))
        return payload if isinstance(payload, dict) else {}
    except (json.JSONDecodeError, urllib.error.URLError, TimeoutError, http.client.RemoteDisconnected):
        return {}


def parse_x_status_id(url: str) -> tuple[str | None, str | None]:
    match = re.search(r"(?:x|twitter)\.com/([^/]+)/status/(\d+)", url)
    if not match:
        return None, None
    return match.group(1), match.group(2)


def fetch_x_article_evidence(url: str, *, max_text_chars: int = 12000) -> dict[str, Any]:
    handle, status_id = parse_x_status_id(url)
    raw_texts: list[dict[str, str]] = []
    raw_jsons: list[dict[str, Any]] = []
    source_links = [url]
    title = "X article evidence"
    if status_id:
        for service in ("https://api.vxtwitter.com", "https://api.fxtwitter.com"):
            payload = _request_json(f"{service}/status/{status_id}")
            if payload:
                raw_jsons.append({"source": service, "payload": payload})
                tweet = payload.get("tweet") if isinstance(payload.get("tweet"), dict) else payload
                article = payload.get("article") if isinstance(payload.get("article"), dict) else tweet.get("article") if isinstance(tweet, dict) else {}
                if isinstance(article, dict):
                    title = str(article.get("title") or title)
                    preview = str(article.get("preview_text") or "")
                    if preview:
                        raw_texts.append({"source": service, "text": preview[:max_text_chars]})
                text = str(tweet.get("text") or tweet.get("raw_text", {}).get("text") or "") if isinstance(tweet, dict) else ""
                if text:
                    raw_texts.append({"source": service, "text": text[:max_text_chars]})
        jina_status = f"https://r.jina.ai/http://x.com/{handle}/status/{status_id}" if handle else f"https://r.jina.ai/http://x.com/i/status/{status_id}"
        try:
            text = _request_text(jina_status)
            raw_texts.append({"source": "jina_x_status", "text": text[:max_text_chars]})
        except (urllib.error.URLError, TimeoutError, http.client.RemoteDisconnected):
            pass
    return {
        "title": title,
        "source_url": url,
        "source_links": source_links,
        "raw_jsons": raw_jsons,
        "raw_texts": raw_texts,
        "fetched_at": utc_now(),
        "note": "External article evidence is stored as metadata, links, summaries, and short excerpts for research comparison.",
    }


def compact_source_pack(source_pack: dict[str, Any], *, max_excerpt_chars: int = 1800) -> dict[str, Any]:
    excerpts: list[dict[str, Any]] = []
    for item in source_pack.get("raw_texts") or []:
        text = str(item.get("text") or "")
        if not text.strip():
            continue
        excerpts.append(
            {
                "source": item.get("source") or "unknown",
                "text": text[:max_excerpt_chars],
                "truncated": len(text) > max_excerpt_chars,
            }
        )
    evidence_summary = "\n".join(
        [
            f"Title: {source_pack.get('title') or 'Untitled'}",
            f"Primary URL: {source_pack.get('source_url')}",
            "Known context: X/Fx/Vx/Jina/metadata evidence plus public search-derived title and preview when available.",
            "Copyright note: use source links, summary, and short excerpts. Do not quote long copyrighted passages.",
        ]
    )
    return {
        "title": source_pack.get("title") or "Untitled",
        "source_url": source_pack.get("source_url"),
        "source_links": list(dict.fromkeys(source_pack.get("source_links") or [])),
        "evidence_summary": evidence_summary,
        "short_excerpts": excerpts,
        "raw_json_count": len(source_pack.get("raw_jsons") or []),
        "fetched_at": source_pack.get("fetched_at") or utc_now(),
    }


def build_round_task(
    *,
    source_pack: dict[str, Any],
    role: dict[str, Any],
    round_index: int,
    prior_answers: list[dict[str, Any]],
) -> str:
    round_spec = FOLLOWUP_ROUNDS[round_index]
    prior = [
        {
            "round_id": item.get("round_id"),
            "answer_summary": str(item.get("answer_markdown") or item.get("summary") or "")[:1200],
        }
        for item in prior_answers[-3:]
    ]
    if isinstance(role.get("lens_profile"), dict):
        lens_task = build_expert_lens_task(
            source_pack=source_pack,
            lens_profile=role["lens_profile"],
            prior_findings=prior,
        )
        return "\n".join(
            [
                lens_task,
                "",
                f"Round: {round_spec['focus']}",
                "",
                "Round-specific instruction:",
                round_spec["instruction"],
                "",
                "Return JSON with answer_markdown, key_claims, research_hypotheses, experiment_ideas, method_transfer, blind_spots, harness_implications, followup_questions, source_urls, and uncertainty.",
                "Do not quote long copyrighted passages. Use short citations and source URLs instead.",
            ]
        )
    return "\n".join(
        [
            f"Role: {role['name']}",
            f"Role stance: {role['stance']}",
            f"Round: {round_spec['focus']}",
            "",
            "Source evidence pack:",
            json.dumps(source_pack, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Prior answers from this same model/role path:",
            json.dumps(prior, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Instruction:",
            round_spec["instruction"],
            "",
            "Return JSON with answer_markdown, key_claims, research_hypotheses, experiment_ideas, harness_implications, followup_questions, source_urls, and uncertainty.",
            "Do not quote long copyrighted passages. Use short citations and source URLs instead.",
        ]
    )


def _output_contract() -> dict[str, Any]:
    return {
        "required_fields": ["answer_markdown", "key_claims", "research_hypotheses", "experiment_ideas", "harness_implications", "source_urls", "uncertainty"],
        "properties": {
            "answer_markdown": "full original model answer for this round",
            "key_claims": ["evidence-grounded claims"],
            "research_hypotheses": ["new hypotheses"],
            "experiment_ideas": ["concrete experiments"],
            "harness_implications": ["changes for GetInformation harness"],
            "followup_questions": ["questions for next round"],
            "source_urls": ["urls"],
            "uncertainty": "uncertainty and missing evidence",
        },
    }


def normalize_model_response(response: dict[str, Any]) -> dict[str, Any]:
    """Normalize provider quirks while preserving the raw AI trace metadata."""

    if response.get("answer_markdown"):
        return response
    properties = response.get("properties")
    if not isinstance(properties, dict) or not properties.get("answer_markdown"):
        return response
    normalized = {**response, **properties}
    normalized["_ai"] = response.get("_ai", {})
    normalized["_raw_response_shape"] = "properties_wrapped"
    return normalized


def normalize_role_display(role: dict[str, Any]) -> dict[str, Any]:
    """Keep old experiment records readable after role wording changes."""

    if role.get("id") != "direct_model_analysis":
        return role
    return {
        **role,
        "id": "detailed_research_analysis",
        "name": "Detailed research analysis",
        "stance": "Analyze the article in detail as a frontier AI systems researcher. Focus on mechanisms, assumptions, research questions, experiments, and harness implications.",
    }


def run_role_model_experiment(
    *,
    source_url: str,
    artifact_dir: Path,
    run_id: str,
    roles: list[dict[str, str]] | None = None,
    model_specs: list[dict[str, str]] | None = None,
    rounds: int = 4,
    mode: str = "dynamic",
) -> dict[str, Any]:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    source_raw = fetch_x_article_evidence(source_url)
    source_pack = compact_source_pack(source_raw)
    (artifact_dir / "source-pack.json").write_text(json.dumps(source_pack, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    raw_dir = artifact_dir / "source-raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "metadata.json").write_text(json.dumps(source_raw, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    selected_roles = roles or DEFAULT_ROLES
    selected_models = model_specs or DEFAULT_MODEL_SPECS
    transcript_path = artifact_dir / "model-role-transcripts.jsonl"
    results: list[dict[str, Any]] = []
    for model_spec in selected_models:
        for role in selected_roles:
            prior_answers: list[dict[str, Any]] = []
            for round_index in range(min(rounds, len(FOLLOWUP_ROUNDS))):
                round_spec = FOLLOWUP_ROUNDS[round_index]
                task = build_round_task(
                    source_pack=source_pack,
                    role=role,
                    round_index=round_index,
                    prior_answers=prior_answers,
                )
                response = run_ai_json_agent(
                    agent_id=model_spec["agent_id"],
                    task=task,
                    evidence_pack={
                        "source_pack": source_pack,
                        "role": role,
                        "model_spec": model_spec,
                        "round": round_spec,
                        "prior_answers": prior_answers,
                    },
                    output_contract=_output_contract(),
                    artifact_dir=artifact_dir,
                    run_id=run_id,
                    mode=mode,
                    fallback={
                        "answer_markdown": "Model unavailable or credentials missing for this round.",
                        "key_claims": [],
                        "research_hypotheses": [],
                        "experiment_ideas": [],
                        "harness_implications": [],
                        "followup_questions": [],
                        "source_urls": [source_url],
                        "uncertainty": "No model response was available.",
                    },
                    timeout=300.0,
                )
                normalized_response = normalize_model_response(response)
                record = {
                    "run_id": run_id,
                    "model": model_spec,
                    "role": role,
                    "round_id": round_spec["id"],
                    "round_index": round_index,
                    "response": normalized_response,
                    "at": utc_now(),
                }
                append_jsonl(transcript_path, record)
                prior_answers.append({"round_id": round_spec["id"], **normalized_response})
                results.append(record)
    summary = {
        "run_id": run_id,
        "source_url": source_url,
        "artifact_dir": str(artifact_dir),
        "model_count": len(selected_models),
        "role_count": len(selected_roles),
        "rounds_per_pair": min(rounds, len(FOLLOWUP_ROUNDS)),
        "transcript_count": len(results),
        "transcript_path": str(transcript_path),
    }
    (artifact_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    render_experiment_markdown(artifact_dir=artifact_dir, source_pack=source_pack, records=results, summary=summary)
    return summary


def render_experiment_markdown(
    *,
    artifact_dir: Path,
    source_pack: dict[str, Any],
    records: list[dict[str, Any]],
    summary: dict[str, Any],
) -> Path:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for record in records:
        role = normalize_role_display(record["role"])
        key = (record["model"]["label"], role["name"])
        grouped.setdefault(key, []).append(record)
    status_rows = []
    for (model_label, role_name), group in grouped.items():
        pass_count = sum(1 for record in group if record.get("response", {}).get("_ai", {}).get("status") == "pass")
        fallback_count = len(group) - pass_count
        round_status = ", ".join(
            f"{record['round_id']}={record.get('response', {}).get('_ai', {}).get('status', 'unknown')}" for record in group
        )
        status_rows.append((model_label, role_name, pass_count, fallback_count, round_status))
    lines = [
        "# Role / Model Agentic Engineering Experiment",
        "",
        f"- Source: {source_pack.get('source_url')}",
        f"- Title: {source_pack.get('title')}",
        f"- Transcript count: {summary['transcript_count']}",
        "",
        "## Reading Guide",
        "",
        "- `pass` means the configured model returned a parseable JSON answer for that round.",
        "- `fallback` means the provider/key/network route failed and the transcript records the gap instead of inventing a result.",
        "- Each role follows the same four-round path: initial analysis, latent connections, experiments, and harness changes.",
        "",
        "## Run Status",
        "",
        "| Model | Role | Pass | Fallback | Rounds |",
        "| --- | --- | ---: | ---: | --- |",
        *[
            f"| {model_label} | {role_name} | {pass_count} | {fallback_count} | {round_status} |"
            for model_label, role_name, pass_count, fallback_count, round_status in status_rows
        ],
        "",
        "## Source Evidence",
        "",
        source_pack.get("evidence_summary", ""),
        "",
    ]
    for excerpt in source_pack.get("short_excerpts") or []:
        text = str(excerpt.get("text") or "").strip()
        if not text:
            continue
        lines.extend([f"> {text.replace(chr(10), chr(10) + '> ')}", ""])
    lines.append("## Model / Role Transcripts")
    lines.append("")
    for (model_label, role_name), group in grouped.items():
        lines.extend([f"### {model_label} · {role_name}", ""])
        for record in group:
            response = record["response"]
            status = response.get("_ai", {}).get("status") if isinstance(response.get("_ai"), dict) else "unknown"
            answer_markdown = response.get("answer_markdown")
            if not answer_markdown and isinstance(response.get("properties"), dict):
                answer_markdown = response["properties"].get("answer_markdown")
            lines.extend(
                [
                    f"#### {record['round_id']} · status: {status}",
                    "",
                    str(answer_markdown or ""),
                    "",
                ]
            )
    output = artifact_dir / "comparison-report.md"
    output.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return output
