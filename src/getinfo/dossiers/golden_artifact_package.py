from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
from typing import Any


def _items(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _title(manifest: dict[str, Any]) -> str:
    dossier = _mapping(manifest.get("dossier"))
    explicit = str(dossier.get("title") or manifest.get("case_title") or manifest.get("title") or "").strip()
    if explicit:
        return explicit
    return str(manifest.get("case_id") or "Research dossier").replace("_", " ").title()


def _strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def semantic_projection(manifest: dict[str, Any]) -> dict[str, Any]:
    dossier = _mapping(manifest.get("dossier"))
    evidence = _items(manifest.get("evidence"))
    evidence_ids = [
        str(item.get("id") or "") for item in evidence if str(item.get("id") or "")
    ]
    questions = _items(manifest.get("questions"))
    hypotheses = _items(manifest.get("hypotheses"))
    forecasts = _items(manifest.get("forecasts"))
    research_actions = _items(manifest.get("research_actions"))
    experiments = _items(manifest.get("experiments"))
    return {
        "case_id": str(manifest.get("case_id") or ""),
        "dossier_id": str(manifest.get("dossier_id") or ""),
        "snapshot_sha256": str(_mapping(manifest.get("dossier_snapshot")).get("content_sha256") or ""),
        "title": _title(manifest),
        "thesis": str(dossier.get("thesis") or manifest.get("thesis") or ""),
        "evidence_ids": evidence_ids,
        "source_ids": evidence_ids,
        "evidence": [
            {
                "id": str(item.get("id") or ""),
                "source_family": str(item.get("source_family") or ""),
                "source_url": str(item.get("source_url") or ""),
                "document_id": str(item.get("document_id") or ""),
                "full_text_status": str(item.get("full_text_status") or ""),
                "content_sha256": str(
                    item.get("content_sha256") or item.get("content_hash") or ""
                ),
            }
            for item in evidence
        ],
        "question_ids": [str(item.get("id") or "") for item in questions if str(item.get("id") or "")],
        "questions": [
            {
                "id": str(item.get("id") or ""),
                "parent_question_id": str(
                    item.get("parent_question_id") or item.get("parent_id") or ""
                ),
                "depth": int(item.get("depth") or 0),
                "question": str(
                    item.get("question") or item.get("question_text") or ""
                ),
                "answer_summary": str(item.get("answer_summary") or ""),
                "evidence_ids": _strings(item.get("evidence_ids")),
            }
            for item in questions
        ],
        "hypothesis_ids": [str(item.get("id") or "") for item in hypotheses if str(item.get("id") or "")],
        "hypotheses": [
            {
                "id": str(item.get("id") or ""),
                "statement": str(item.get("statement") or ""),
                "falsification_criteria": str(
                    item.get("falsification_criteria") or ""
                ),
                "confidence": item.get("confidence"),
                "evidence_ids": _strings(item.get("evidence_ids")),
            }
            for item in hypotheses
        ],
        "forecast_ids": [str(item.get("id") or "") for item in forecasts if str(item.get("id") or "")],
        "forecasts": [
            {
                "id": str(item.get("id") or ""),
                "forecast": str(
                    item.get("forecast")
                    or item.get("forecast_text")
                    or item.get("text")
                    or ""
                ),
                "horizon": str(item.get("horizon") or ""),
                "triggers": _strings(
                    item.get("triggers") or item.get("trigger_conditions")
                ),
                "disconfirming_conditions": _strings(
                    item.get("disconfirming_conditions")
                ),
                "evidence_ids": _strings(item.get("evidence_ids")),
            }
            for item in forecasts
        ],
        "research_action_ids": [str(item.get("id") or "") for item in research_actions if str(item.get("id") or "")],
        "research_actions": [
            {
                "id": str(item.get("id") or ""),
                "status": str(item.get("status") or ""),
                "action_type": str(item.get("action_type") or ""),
                "artifact_paths": _strings(item.get("artifact_paths")),
                "evidence_ids": _strings(item.get("evidence_ids")),
            }
            for item in research_actions
        ],
        "experiment_ids": [str(item.get("id") or "") for item in experiments if str(item.get("id") or "")],
        "experiments": [
            {
                "id": str(item.get("id") or ""),
                "status": str(item.get("status") or ""),
                "measurement_class": str(item.get("measurement_class") or ""),
                "baseline": {
                    "name": str(_mapping(item.get("baseline")).get("name") or ""),
                    "value": _mapping(item.get("baseline")).get("value"),
                },
                "metric": {
                    "name": str(_mapping(item.get("metric")).get("name") or ""),
                    "value": _mapping(item.get("metric")).get("value"),
                },
                "decision": str(item.get("decision") or ""),
                "evidence_ids": _strings(item.get("evidence_ids")),
            }
            for item in experiments
        ],
        "claims": [str(item.get("statement") or "") for item in hypotheses if str(item.get("statement") or "").strip()],
    }


def semantic_visibility_tokens(projection: dict[str, Any]) -> list[str]:
    tokens = [
        str(projection.get("title") or ""),
        str(projection.get("thesis") or ""),
    ]
    for item in _items(projection.get("evidence")):
        tokens.extend(
            str(item.get(key) or "")
            for key in ("id", "source_family", "source_url")
        )
    for item in _items(projection.get("questions")):
        tokens.append(str(item.get("question") or ""))
    for item in _items(projection.get("hypotheses")):
        tokens.extend(
            str(item.get(key) or "")
            for key in ("statement", "falsification_criteria")
        )
    for item in _items(projection.get("forecasts")):
        tokens.extend(
            [
                str(item.get("forecast") or ""),
                str(item.get("horizon") or ""),
                *_strings(item.get("triggers")),
                *_strings(item.get("disconfirming_conditions")),
            ]
        )
    for item in _items(projection.get("research_actions")):
        tokens.extend(
            str(item.get(key) or "") for key in ("id", "status", "action_type")
        )
    for item in _items(projection.get("experiments")):
        baseline = _mapping(item.get("baseline"))
        metric = _mapping(item.get("metric"))
        tokens.extend(
            [
                str(item.get("id") or ""),
                str(item.get("status") or ""),
                str(item.get("measurement_class") or ""),
                str(baseline.get("name") or ""),
                str(baseline.get("value") if baseline.get("value") is not None else ""),
                str(metric.get("name") or ""),
                str(metric.get("value") if metric.get("value") is not None else ""),
                str(item.get("decision") or ""),
            ]
        )
    return list(dict.fromkeys(token for token in tokens if token.strip()))


def _projection_marker(projection: dict[str, Any]) -> str:
    return f"<!-- getinfo-semantic-projection\n{_canonical(projection)}\n-->"


def _markdown_body(manifest: dict[str, Any], *, title: str) -> str:
    dossier = _mapping(manifest.get("dossier"))
    lines = [f"# {title}", ""]
    thesis = str(dossier.get("thesis") or manifest.get("thesis") or "").strip()
    if thesis:
        lines.extend(["## Research Thesis", "", thesis, ""])

    lines.extend(["## Evidence", ""])
    for item in _items(manifest.get("evidence")):
        evidence_id = str(item.get("id") or "evidence")
        family = str(item.get("source_family") or "source")
        url = str(item.get("source_url") or "").strip()
        label = f"{evidence_id} - {family}"
        lines.append(f"- [{label}]({url})" if url else f"- {label}")
    lines.extend(["", "## Research Questions", ""])
    for item in _items(manifest.get("questions")):
        indent = "  " * max(0, int(item.get("depth") or 0))
        lines.append(f"{indent}- {str(item.get('question') or item.get('question_text') or '').strip()}")
    lines.extend(["", "## Falsifiable Hypotheses", ""])
    for item in _items(manifest.get("hypotheses")):
        statement = str(item.get("statement") or "").strip()
        falsifier = str(item.get("falsification_criteria") or "").strip()
        lines.append(f"- **{statement}**")
        if falsifier:
            lines.append(f"  - Falsifier: {falsifier}")
    lines.extend(["", "## Experiments And Actions", ""])
    for item in _items(manifest.get("experiments")):
        baseline = _mapping(item.get("baseline"))
        metric = _mapping(item.get("metric"))
        lines.append(
            f"- Experiment `{item.get('id', '')}`: status={item.get('status', '')}; "
            f"class={item.get('measurement_class', '')}; decision={item.get('decision', 'proposal')}"
        )
        lines.append(
            f"  - Baseline: {baseline.get('name', '')} = {baseline.get('value', '')}"
        )
        lines.append(
            f"  - Metric: {metric.get('name', '')} = {metric.get('value', '')}"
        )
        evidence_ids = _strings(item.get("evidence_ids"))
        if evidence_ids:
            lines.append(f"  - Evidence: {', '.join(evidence_ids)}")
    for item in _items(manifest.get("research_actions")):
        lines.append(
            f"- Action `{item.get('id', '')}`: status={item.get('status', '')}; "
            f"type={item.get('action_type', '')}"
        )
        evidence_ids = _strings(item.get("evidence_ids"))
        if evidence_ids:
            lines.append(f"  - Evidence: {', '.join(evidence_ids)}")
    lines.extend(["", "## Forecast Ledger", ""])
    for item in _items(manifest.get("forecasts")):
        forecast = str(
            item.get("forecast")
            or item.get("forecast_text")
            or item.get("text")
            or ""
        ).strip()
        lines.append(
            f"- {forecast} ({str(item.get('horizon') or '').strip()})"
        )
        triggers = _strings(
            item.get("triggers") or item.get("trigger_conditions")
        )
        disconfirming = _strings(item.get("disconfirming_conditions"))
        evidence_ids = _strings(item.get("evidence_ids"))
        if triggers:
            lines.append(f"  - Triggers: {'; '.join(triggers)}")
        if disconfirming:
            lines.append(f"  - Disconfirming: {'; '.join(disconfirming)}")
        if evidence_ids:
            lines.append(f"  - Evidence: {', '.join(evidence_ids)}")
    return "\n".join(lines).rstrip() + "\n"


def _html_document(markdown_body: str, *, title: str, marker: str) -> str:
    paragraphs = "\n".join(
        f"<p>{html.escape(line)}</p>" if line and not line.startswith("#") else
        (f"<h{min(3, len(line) - len(line.lstrip('#')))}>{html.escape(line.lstrip('#').strip())}</h{min(3, len(line) - len(line.lstrip('#')))}>" if line.startswith("#") else "")
        for line in markdown_body.splitlines()
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <style>
    :root {{ color-scheme: light dark; --ink: #202124; --paper: #f7f7f5; --line: #c9cbc8; }}
    body {{ margin: 0; background: var(--paper); color: var(--ink); font: 16px/1.65 system-ui, sans-serif; }}
    main {{ width: min(900px, calc(100% - 40px)); margin: 40px auto 80px; }}
    h1 {{ font-size: 34px; font-weight: 650; margin: 0 0 32px; }}
    h2 {{ font-size: 20px; border-top: 1px solid var(--line); padding-top: 24px; margin-top: 36px; }}
    p {{ white-space: pre-wrap; margin: 8px 0; }}
    @media (prefers-color-scheme: dark) {{ :root {{ --ink: #e8eaed; --paper: #171717; --line: #3c4043; }} }}
  </style>
</head>
<body><main>{paragraphs}</main>{marker}</body>
</html>
"""


def _write_view(path: Path, content: str) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = content.encode("utf-8")
    path.write_bytes(encoded)
    return {"path": str(path), "content_sha256": _sha256_bytes(encoded), "size_bytes": len(encoded)}


def render_golden_artifact_package(
    manifest: dict[str, Any],
    *,
    output_dir: str | Path,
) -> dict[str, Any]:
    output_root = Path(output_dir)
    title = _title(manifest)
    projection = semantic_projection(manifest)
    semantic_hash = _sha256_bytes(_canonical(projection).encode("utf-8"))
    marker = _projection_marker(projection)
    markdown_body = _markdown_body(manifest, title=title)

    views: dict[str, dict[str, Any]] = {}
    views["markdown"] = _write_view(output_root / "dossier.md", markdown_body + "\n" + marker + "\n")
    studyos_frontmatter = (
        "---\n"
        f"dossier_id: {json.dumps(str(manifest.get('dossier_id') or ''))}\n"
        f"case_id: {json.dumps(str(manifest.get('case_id') or ''))}\n"
        "artifact_type: golden_dossier\n"
        "---\n\n"
    )
    views["studyos"] = _write_view(
        output_root / "dossier.studyos.md",
        studyos_frontmatter + markdown_body + "\n" + marker + "\n",
    )
    views["html"] = _write_view(
        output_root / "dossier.html",
        _html_document(markdown_body, title=title, marker=marker),
    )
    dashboard_payload = {
        "schemaVersion": 1,
        "title": title,
        "dossier_id": str(manifest.get("dossier_id") or ""),
        "case_id": str(manifest.get("case_id") or ""),
        "getinfo_semantic_projection": projection,
        "reader_semantics": projection,
        "summary": {
            "evidenceCount": len(_items(manifest.get("evidence"))),
            "questionCount": len(_items(manifest.get("questions"))),
            "hypothesisCount": len(_items(manifest.get("hypotheses"))),
            "experimentCount": len(_items(manifest.get("experiments"))),
        },
    }
    views["dashboard"] = _write_view(
        output_root / "dossier.dashboard.json",
        json.dumps(dashboard_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    for payload in views.values():
        payload["semantic_hash"] = semantic_hash
    return {
        "status": "pass",
        "title": title,
        "semantic_projection": projection,
        "semantic_hash": semantic_hash,
        "views": views,
    }
