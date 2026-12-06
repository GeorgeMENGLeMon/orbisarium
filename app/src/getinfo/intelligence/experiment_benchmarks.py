from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any


SUPPORTED_BENCHMARK_PROFILES = {"evidence_bound_promotion"}


def _strings(value: object) -> list[str]:
    if not isinstance(value, (list, tuple, set)):
        return []
    return list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _evidence_rows(
    conn: sqlite3.Connection,
    *,
    evidence_ids: list[str],
    limit: int = 8,
) -> list[dict[str, Any]]:
    if not evidence_ids:
        return []
    placeholders = ",".join("?" for _ in evidence_ids)
    dossier_rows = conn.execute(
        f"""
        SELECT de.evidence_id, de.source_document_id AS document_id,
               de.document_chunk_id AS chunk_id, sd.source_url, sd.title,
               sd.extraction_method, dc.text, dc.content_hash
        FROM dossier_evidence de
        JOIN source_documents sd ON sd.id=de.source_document_id
        JOIN document_chunks dc
          ON dc.id=de.document_chunk_id AND dc.document_id=sd.id
        WHERE de.evidence_id IN ({placeholders})
        ORDER BY de.position ASC, de.evidence_id ASC
        LIMIT ?
        """,
        (*evidence_ids, limit),
    ).fetchall()
    rows = [dict(row) for row in dossier_rows]
    if rows:
        return rows
    normalized_rows = conn.execute(
        f"""
        SELECT ne.id AS evidence_id, sd.id AS document_id, dc.id AS chunk_id,
               sd.source_url, sd.title, sd.extraction_method, dc.text,
               dc.content_hash
        FROM normalized_events ne
        JOIN source_documents sd ON sd.normalized_event_id=ne.id
        JOIN document_chunks dc ON dc.document_id=sd.id
        WHERE ne.id IN ({placeholders})
        ORDER BY ne.id ASC, dc.chunk_index ASC
        LIMIT ?
        """,
        (*evidence_ids, limit),
    ).fetchall()
    return [dict(row) for row in normalized_rows]


def _benchmark_cases(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for row in rows:
        text = str(row.get("text") or "")
        expected_hash = str(row.get("content_hash") or "").strip()
        if not expected_hash:
            expected_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        base = {
            "evidence_id": str(row.get("evidence_id") or ""),
            "document_id": str(row.get("document_id") or ""),
            "chunk_id": str(row.get("chunk_id") or ""),
            "source_url": str(row.get("source_url") or ""),
            "title": str(row.get("title") or ""),
            "char_count": len(text),
            "expected_content_sha256": expected_hash,
            "observed_content_sha256": expected_hash,
            "label": 1,
            "mutation": "intact_live_evidence",
        }
        cases.append(base)
        cases.append(
            {
                **base,
                "evidence_id": f"unbound:{base['evidence_id']}",
                "label": 0,
                "mutation": "unbound_evidence_id",
            }
        )
        cases.append(
            {
                **base,
                "observed_content_sha256": "0" * 64,
                "label": 0,
                "mutation": "content_hash_mismatch",
            }
        )
        cases.append(
            {
                **base,
                "source_url": "",
                "label": 0,
                "mutation": "missing_source_provenance",
            }
        )
    return cases


def _benchmark_script() -> str:
    return """import json

payload = json.load(open('benchmark_cases.json', encoding='utf-8'))
cases = payload['cases']
authorized = set(payload['authorized_evidence_ids'])

def baseline_accepts(case):
    return bool(case.get('title')) and int(case.get('char_count') or 0) >= 80

def verifier_accepts(case):
    return bool(
        case.get('evidence_id') in authorized
        and case.get('document_id')
        and case.get('chunk_id')
        and case.get('source_url')
        and case.get('expected_content_sha256')
        and case.get('expected_content_sha256') == case.get('observed_content_sha256')
    )

def evaluate(predict):
    tp = tn = fp = fn = 0
    for case in cases:
        expected = bool(case['label'])
        predicted = bool(predict(case))
        if expected and predicted:
            tp += 1
        elif expected and not predicted:
            fn += 1
        elif not expected and predicted:
            fp += 1
        else:
            tn += 1
    tpr = tp / (tp + fn) if tp + fn else 0.0
    tnr = tn / (tn + fp) if tn + fp else 0.0
    return {
        'balanced_accuracy': round((tpr + tnr) / 2, 6),
        'false_promotion_rate': round(fp / (fp + tn), 6) if fp + tn else 0.0,
        'tp': tp,
        'tn': tn,
        'fp': fp,
        'fn': fn,
    }

baseline = evaluate(baseline_accepts)
candidate = evaluate(verifier_accepts)
metrics = {
    'baseline_score': baseline['balanced_accuracy'],
    'candidate_score': candidate['balanced_accuracy'],
    'delta': round(candidate['balanced_accuracy'] - baseline['balanced_accuracy'], 6),
    'sample_count': len(cases),
    'positive_count': sum(1 for case in cases if case['label']),
    'negative_count': sum(1 for case in cases if not case['label']),
    'baseline_false_promotion_rate': baseline['false_promotion_rate'],
    'candidate_false_promotion_rate': candidate['false_promotion_rate'],
    'baseline_confusion': baseline,
    'candidate_confusion': candidate,
    'benchmark_scope': 'live evidence plus controlled provenance perturbations',
}
open('metrics.json', 'w', encoding='utf-8').write(json.dumps(metrics, sort_keys=True))
print(json.dumps(metrics, sort_keys=True))
"""


def build_experiment_benchmark_plan(
    conn: sqlite3.Connection,
    *,
    profile: str,
    topic_id: str,
    evidence_ids: object,
) -> dict[str, Any] | None:
    """Compile one bounded benchmark from evidence already accepted by the run.

    The benchmark input is generated from live source-document chunks. Negative
    cases are controlled provenance perturbations, so the result measures the
    verifier policy rather than pretending to establish a broader scientific
    claim about model quality.
    """

    if profile not in SUPPORTED_BENCHMARK_PROFILES:
        raise ValueError(f"unsupported experiment benchmark profile: {profile}")
    authorized_evidence_ids = _strings(evidence_ids)
    rows = _evidence_rows(conn, evidence_ids=authorized_evidence_ids)
    cases = _benchmark_cases(rows)
    if not rows or not cases:
        return None
    fixture = {
        "schema_version": 1,
        "topic_id": topic_id,
        "authorized_evidence_ids": authorized_evidence_ids,
        "cases": cases,
    }
    return {
        "title": "Evidence-bound promotion verifier controlled benchmark",
        "dataset": (
            f"{len(rows)} live source-document chunks from the current topic, expanded into "
            f"{len(cases)} intact and controlled provenance-perturbation cases."
        ),
        "code_plan": (
            "Compare a surface-completeness baseline with an evidence-aware verifier that "
            "requires an authorized evidence id, exact document/chunk binding, source URL, "
            "and matching content hash."
        ),
        "compute_estimate": "CPU-only isolated Python process; expected runtime under one second.",
        "evaluation_metric": "evidence_integrity_balanced_accuracy",
        "minimal_experiment": (
            "Run both policies on the same live-evidence benchmark and compare balanced "
            "accuracy and false-promotion rate."
        ),
        "falsification_criteria": (
            "Reject the verifier hypothesis if balanced-accuracy improvement is below 0.20, "
            "if any intact evidence is rejected, or if provenance perturbations remain promotable."
        ),
        "limitations": [
            "The negative cases are controlled perturbations, not naturally occurring annotation errors.",
            "The result evaluates evidence-integrity promotion, not general scientific correctness.",
        ],
        "evidence_ids": authorized_evidence_ids,
        "execution": {
            "mode": "python_script_smoke_test",
            "measurement_class": "implementation_validation",
            "metric_name": "evidence_integrity_balanced_accuracy",
            "benchmark_generated_from_live_evidence": True,
            "timeout_seconds": 10,
            "entrypoint": "run_experiment.py",
            "files": [
                {
                    "path": "benchmark_cases.json",
                    "content": json.dumps(fixture, ensure_ascii=False, sort_keys=True),
                },
                {"path": "run_experiment.py", "content": _benchmark_script()},
            ],
            "expected_metrics_file": "metrics.json",
            "pass_condition": {"metric": "delta", "op": ">=", "value": 0.20},
        },
    }
