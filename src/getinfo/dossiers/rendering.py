from __future__ import annotations

import html
from typing import Any, Iterable


def _items(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _text(value: Any, fallback: str = "") -> str:
    rendered = str(value or "").strip()
    return rendered or fallback


def _percentage(value: Any) -> str:
    try:
        return f"{float(value) * 100:.0f}%"
    except (TypeError, ValueError):
        return "unknown"


def _evidence_markdown(item: dict[str, Any]) -> str:
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    title = _text(raw.get("title"), _text(item.get("source_document_id"), item.get("evidence_id")))
    source_url = _text(raw.get("source_url") or raw.get("url"))
    label = f"[{title}]({source_url})" if source_url else f"`{title}`"
    detail = " · ".join(
        part
        for part in (
            _text(item.get("claim_type")),
            _text(item.get("relation_type")),
            _percentage(item.get("confidence")),
            _text(item.get("document_chunk_id")),
        )
        if part
    )
    return f"- {label}" + (f" — {detail}" if detail else "")


def _record_markdown(
    item: dict[str, Any],
    *,
    title_key: str,
    body_keys: Iterable[str],
) -> list[str]:
    title = _text(item.get(title_key), _text(item.get("id"), "Untitled"))
    meta = " · ".join(
        part
        for part in (
            _text(item.get("status")),
            _text(item.get("priority")),
            _percentage(item.get("confidence")) if item.get("confidence") is not None else "",
        )
        if part
    )
    lines = [f"### {title}", ""]
    if meta:
        lines.extend([f"*{meta}*", ""])
    for key in body_keys:
        value = item.get(key)
        if isinstance(value, list):
            if value:
                lines.append(f"- **{key.replace('_', ' ').title()}**: " + "; ".join(map(str, value)))
        elif _text(value):
            lines.append(_text(value))
    lines.append("")
    return lines


def render_dossier_markdown(
    snapshot: dict[str, Any],
    *,
    atlas: dict[str, Any] | None = None,
    experiments: list[dict[str, Any]] | None = None,
) -> str:
    dossier = snapshot.get("dossier") if isinstance(snapshot.get("dossier"), dict) else {}
    title = _text(dossier.get("title"), "Untitled Research Dossier")
    lines = [
        f"# {title}",
        "",
        _text(dossier.get("thesis"), "No research thesis has been recorded."),
        "",
        "## Evidence Ledger",
        "",
    ]
    evidence = _items(snapshot.get("evidence"))
    lines.extend(_evidence_markdown(item) for item in evidence)
    if not evidence:
        lines.append("- No frozen evidence.")
    lines.extend(["", "## Question Tree", ""])
    questions = sorted(
        _items(snapshot.get("questions")),
        key=lambda item: (int(item.get("depth") or 0), str(item.get("priority") or ""), str(item.get("id") or "")),
    )
    for question in questions:
        indent = "  " * int(question.get("depth") or 0)
        answer = _text(question.get("answer_summary"), "open")
        lines.append(
            f"{indent}- **{_text(question.get('question_text'), 'Untitled question')}** "
            f"({answer})"
        )
    if not questions:
        lines.append("- No active research questions.")

    lines.extend(["", "## Hypothesis Portfolio", ""])
    hypotheses = _items(snapshot.get("hypotheses"))
    for hypothesis in hypotheses:
        lines.extend(
            _record_markdown(
                hypothesis,
                title_key="title",
                body_keys=("statement", "falsification_criteria", "evidence_ids"),
            )
        )
    if not hypotheses:
        lines.append("- No active hypotheses.")

    lines.extend(["", "## Paper Atlas", ""])
    if atlas:
        lines.extend(
            [
                f"- Atlas: `{_text(atlas.get('atlas_id'))}`",
                f"- Focal paper: `{_text(atlas.get('focal_paper_id'))}`",
                f"- Version: {atlas.get('version') or 0}",
                f"- Content hash: `{_text(atlas.get('content_hash'))}`",
            ]
        )
    else:
        lines.append("- No Paper Atlas has been frozen for this dossier.")

    lines.extend(["", "## Experiment Ledger", ""])
    experiment_items = experiments or []
    for experiment in experiment_items:
        evaluation = (
            experiment.get("evaluation")
            if isinstance(experiment.get("evaluation"), dict)
            else {}
        )
        decision = (
            experiment.get("decision")
            if isinstance(experiment.get("decision"), dict)
            else {}
        )
        lines.extend(
            [
                f"### {_text(experiment.get('title'), experiment.get('id'))}",
                "",
                f"- Run status: `{_text(experiment.get('status'), 'unknown')}`",
                f"- Experiment type: `{_text(experiment.get('experiment_type'), 'unknown')}`",
                f"- Evaluation: `{_text(evaluation.get('status'), 'not evaluated')}`"
                + (f" — {_text(evaluation.get('finding'))}" if evaluation.get("finding") else ""),
                f"- Decision: `{_text(decision.get('decision_type'), 'pending')}`"
                + (f" — {_text(decision.get('rationale'))}" if decision.get("rationale") else ""),
                "",
            ]
        )
    if not experiment_items:
        lines.append("- No experiment has been linked to this dossier.")

    lines.extend(["", "## Forecast Ledger", ""])
    forecasts = _items(snapshot.get("forecasts"))
    for forecast in forecasts:
        lines.extend(
            _record_markdown(
                forecast,
                title_key="title",
                body_keys=(
                    "forecast_text",
                    "horizon",
                    "trigger_conditions",
                    "disconfirming_conditions",
                ),
            )
        )
    if not forecasts:
        lines.append("- No active forecasts.")

    lines.extend(["", "## Action Ledger", ""])
    actions = _items(snapshot.get("actions"))
    for action in actions:
        lines.extend(
            _record_markdown(
                action,
                title_key="objective",
                body_keys=("action_type", "success_criteria", "due_at"),
            )
        )
    if not actions:
        lines.append("- No queued research actions.")

    lines.extend(
        [
            "",
            "## Provenance",
            "",
            f"- Dossier ID: `{_text(dossier.get('id'))}`",
            f"- Topic ID: `{_text(dossier.get('primary_topic_id'))}`",
            f"- Dossier version: {dossier.get('version') or 0}",
            f"- Frozen evidence count: {len(evidence)}",
            "",
        ]
    )
    return "\n".join(lines)


def _html_record(
    eyebrow: str,
    title: str,
    body: str,
    meta: str = "",
) -> str:
    return (
        '<article class="record">'
        f'<div class="eyebrow">{html.escape(eyebrow)}</div>'
        f"<h3>{html.escape(title)}</h3>"
        f"<p>{html.escape(body)}</p>"
        + (f'<div class="meta">{html.escape(meta)}</div>' if meta else "")
        + "</article>"
    )


def render_dossier_html(
    snapshot: dict[str, Any],
    *,
    atlas: dict[str, Any] | None = None,
    experiments: list[dict[str, Any]] | None = None,
) -> str:
    dossier = snapshot.get("dossier") if isinstance(snapshot.get("dossier"), dict) else {}
    evidence = _items(snapshot.get("evidence"))
    questions = _items(snapshot.get("questions"))
    hypotheses = _items(snapshot.get("hypotheses"))
    forecasts = _items(snapshot.get("forecasts"))
    actions = _items(snapshot.get("actions"))
    experiment_items = experiments or []

    evidence_html = "".join(
        _html_record(
            _text(item.get("claim_type"), "Evidence"),
            _text(
                (item.get("raw") or {}).get("title")
                if isinstance(item.get("raw"), dict)
                else "",
                _text(item.get("source_document_id"), item.get("evidence_id")),
            ),
            _text(
                (item.get("raw") or {}).get("source_url")
                if isinstance(item.get("raw"), dict)
                else "",
                _text(item.get("document_chunk_id")),
            ),
            f"{_text(item.get('relation_type'))} · {_percentage(item.get('confidence'))}",
        )
        for item in evidence
    )
    question_html = "".join(
        _html_record(
            f"Question · depth {item.get('depth') or 0}",
            _text(item.get("question_text"), "Untitled question"),
            _text(item.get("answer_summary"), "Open evidence gap."),
            _text(item.get("status")),
        )
        for item in questions
    )
    hypothesis_html = "".join(
        _html_record(
            "Hypothesis",
            _text(item.get("title"), item.get("id")),
            " ".join(
                part
                for part in (
                    _text(item.get("statement")),
                    (
                        f"Falsify: {_text(item.get('falsification_criteria'))}"
                        if item.get("falsification_criteria")
                        else ""
                    ),
                )
                if part
            ),
            f"{_text(item.get('status'))} · {_percentage(item.get('confidence'))}",
        )
        for item in hypotheses
    )
    experiment_html = "".join(
        _html_record(
            _text(item.get("experiment_type"), "Experiment"),
            _text(item.get("title"), item.get("id")),
            " ".join(
                part
                for part in (
                    _text((item.get("evaluation") or {}).get("finding"))
                    if isinstance(item.get("evaluation"), dict)
                    else "",
                    _text((item.get("decision") or {}).get("rationale"))
                    if isinstance(item.get("decision"), dict)
                    else "",
                )
                if part
            ),
            _text(
                (item.get("decision") or {}).get("decision_type")
                if isinstance(item.get("decision"), dict)
                else "",
                _text(item.get("status")),
            ),
        )
        for item in experiment_items
    )
    forecast_html = "".join(
        _html_record(
            _text(item.get("horizon"), "Forecast"),
            _text(item.get("title"), item.get("id")),
            _text(item.get("forecast_text")),
            f"{_text(item.get('status'))} · {_percentage(item.get('confidence'))}",
        )
        for item in forecasts
    )
    action_html = "".join(
        _html_record(
            _text(item.get("action_type"), "Action"),
            _text(item.get("objective"), item.get("id")),
            "; ".join(map(str, item.get("success_criteria") or [])),
            f"{_text(item.get('status'))} · {_text(item.get('priority'))}",
        )
        for item in actions
    )
    atlas_html = (
        _html_record(
            "Paper Atlas",
            _text(atlas.get("focal_paper_id"), "Focal paper"),
            f"{_text(atlas.get('atlas_id'))} · version {atlas.get('version') or 0}",
            _text(atlas.get("content_hash")),
        )
        if atlas
        else ""
    )

    sections = (
        ("Evidence Ledger", evidence_html),
        ("Question Tree", question_html),
        ("Hypothesis Portfolio", hypothesis_html),
        ("Paper Atlas", atlas_html),
        ("Experiment Ledger", experiment_html),
        ("Forecast Ledger", forecast_html),
        ("Action Ledger", action_html),
    )
    section_html = "".join(
        f"<section><h2>{html.escape(title)}</h2>"
        f'<div class="records">{body or "<p class=empty>No current entries.</p>"}</div>'
        "</section>"
        for title, body in sections
    )
    title = _text(dossier.get("title"), "Untitled Research Dossier")
    thesis = _text(dossier.get("thesis"), "No research thesis has been recorded.")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{html.escape(title)}</title>
  <style>
    :root {{ color-scheme: light dark; --bg:#f6f7f8; --surface:#fff; --ink:#202124; --muted:#6a6f75; --line:#d9dde1; --accent:#47665a; }}
    @media (prefers-color-scheme:dark) {{ :root {{ --bg:#17191b; --surface:#202326; --ink:#edf0f2; --muted:#aab0b5; --line:#353a3f; --accent:#9eb9ad; }} }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    main {{ max-width:1040px; margin:auto; padding:40px 28px 80px; }}
    header {{ border-bottom:2px solid var(--ink); padding-bottom:24px; }}
    h1 {{ font-size:38px; line-height:1.15; margin:8px 0 14px; letter-spacing:0; }}
    h2 {{ font-size:20px; margin:0; padding:16px 0 10px; }}
    h3 {{ font-size:16px; margin:2px 0 6px; }}
    .thesis {{ max-width:76ch; color:var(--muted); font-size:18px; }}
    .ledger {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); border-bottom:1px solid var(--line); }}
    .ledger div {{ padding:13px 10px 13px 0; }}
    .ledger strong {{ display:block; font-size:22px; }}
    section {{ border-bottom:1px solid var(--line); padding-bottom:12px; }}
    .records {{ display:grid; }}
    .record {{ display:grid; grid-template-columns:150px 1fr 180px; gap:16px; padding:14px 0; border-top:1px solid var(--line); }}
    .record p,.meta {{ margin:0; color:var(--muted); }}
    .eyebrow,.meta {{ font-size:12px; }}
    .empty {{ color:var(--muted); }}
    @media(max-width:720px) {{ main {{ padding:24px 18px 60px; }} h1 {{ font-size:30px; }} .ledger {{ grid-template-columns:repeat(2,1fr); }} .record {{ grid-template-columns:1fr; gap:4px; }} }}
  </style>
</head>
<body>
<main data-product="dossier_research_note">
  <header>
    <div class="eyebrow">GetInformation · Research Dossier</div>
    <h1>{html.escape(title)}</h1>
    <div class="thesis">{html.escape(thesis)}</div>
  </header>
  <div class="ledger">
    <div><span class="eyebrow">Evidence</span><strong>{len(evidence)}</strong></div>
    <div><span class="eyebrow">Questions</span><strong>{len(questions)}</strong></div>
    <div><span class="eyebrow">Hypotheses</span><strong>{len(hypotheses)}</strong></div>
    <div><span class="eyebrow">Experiments</span><strong>{len(experiment_items)}</strong></div>
  </div>
  {section_html}
</main>
</body>
</html>
"""
