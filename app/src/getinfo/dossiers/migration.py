from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Sequence

from getinfo.dossiers.models import (
    DossierAction,
    DossierForecast,
    DossierHypothesis,
    DossierStatus,
    ResearchDossier,
)
from getinfo.dossiers.repository import DossierRepository
from getinfo.dossiers.service import DossierService


LEGACY_TABLES = (
    "research_topics",
    "topic_evidence",
    "source_documents",
    "analysis_artifacts",
    "research_hypotheses",
    "forecast_items",
    "experiment_blueprints",
    "experiment_runs",
    "research_action_items",
    "report_outputs",
    "studyos_exports",
)

_NONPRODUCTION_MARKERS = (
    "_test",
    "test_",
    "fixture",
    "smoke",
    "dryrun",
    "dry_run",
    "dry-run",
    "simulation",
    "synthetic",
    "warmup",
    "_gate",
    "gate_",
    "_check",
    "check_",
    "repair_loop",
)


@dataclass(frozen=True)
class MigrationRecord:
    legacy_type: str
    legacy_id: str
    topic_id: str | None
    outcome: str
    target_id: str | None = None
    reason: str | None = None


@dataclass
class MigrationReport:
    dry_run: bool
    source_counts: dict[str, int]
    target_counts_before: dict[str, int]
    target_counts_after: dict[str, int]
    source_sha256: str
    target_sha256: str
    planned_dossiers: int = 0
    planned_imports: int = 0
    planned_skipped: int = 0
    migrated_dossiers: int = 0
    existing_dossiers: int = 0
    imported: int = 0
    deduplicated: int = 0
    skipped: int = 0
    quarantined: int = 0
    failed: int = 0
    records: list[MigrationRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["records"] = [asdict(item) for item in self.records]
        return result


def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"bytes_sha256": hashlib.sha256(value).hexdigest()}
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _canonical_json(value: Any) -> str:
    return json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _stable_id(prefix: str, legacy_type: str, legacy_id: str) -> str:
    digest = hashlib.sha256(
        f"{legacy_type}\0{legacy_id}".encode("utf-8")
    ).hexdigest()[:32]
    return f"{prefix}_{digest}"


def _legacy_evidence_id(table: str, legacy_id: str) -> str:
    return f"legacy:{table}:{legacy_id}"


def _row_dict(cursor: Any, row: Sequence[Any]) -> dict[str, Any]:
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


def _table_exists(connection: Any, table: str) -> bool:
    cursor = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    )
    return cursor.fetchone() is not None


def _read_table(connection: Any, table: str) -> list[dict[str, Any]]:
    if not _table_exists(connection, table):
        return []
    cursor = connection.execute(f'SELECT * FROM "{table}" ORDER BY id')
    return [_row_dict(cursor, row) for row in cursor.fetchall()]


def _source_state(connection: Any) -> dict[str, list[dict[str, Any]]]:
    return {table: _read_table(connection, table) for table in LEGACY_TABLES}


def _source_digest(state: dict[str, list[dict[str, Any]]]) -> str:
    return hashlib.sha256(_canonical_json(state).encode("utf-8")).hexdigest()


def _slug(title: str, topic_id: str) -> str:
    title_slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    base = title_slug or re.sub(r"[^a-z0-9]+", "-", topic_id.lower()).strip("-")
    digest = hashlib.sha256(topic_id.encode("utf-8")).hexdigest()[:8]
    return f"legacy-{base[:64]}-{digest}"


def _normalize_confidence(value: Any) -> float:
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return 0.0
    if confidence > 1.0:
        confidence /= 100.0
    return max(0.0, min(1.0, confidence))


def _is_nonproduction(table: str, row: dict[str, Any]) -> str | None:
    if table not in {
        "analysis_artifacts",
        "experiment_blueprints",
        "experiment_runs",
        "report_outputs",
        "studyos_exports",
    }:
        return None
    raw = _loads(row.get("raw_json"), {})
    if isinstance(raw, dict) and raw.get("synthetic") is True:
        return "explicit synthetic record"
    fields = (
        row.get("id"),
        row.get("run_id"),
        row.get("analysis_run_id"),
        row.get("artifact_path"),
        row.get("source_path"),
        row.get("target_path"),
    )
    text = " ".join(str(value).lower() for value in fields if value)
    marker = next((item for item in _NONPRODUCTION_MARKERS if item in text), None)
    return f"non-production marker: {marker}" if marker else None


def _group_by(rows: Iterable[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        value = row.get(key)
        if value is None:
            continue
        result.setdefault(str(value), []).append(row)
    return result


def _output_topics(
    reports: list[dict[str, Any]],
    evidence_topics_by_ref: dict[str, set[str]],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    report_topics: dict[str, set[str]] = {}
    for row in reports:
        report_id = str(row["id"])
        raw = _loads(row.get("raw_json"), {})
        topic_ids: set[str] = set()
        if isinstance(raw, dict):
            raw_topic_ids = raw.get("topic_ids", [])
            if isinstance(raw_topic_ids, str):
                raw_topic_ids = [raw_topic_ids]
            topic_ids.update(str(item) for item in raw_topic_ids if item)
            if raw.get("topic_id"):
                topic_ids.add(str(raw["topic_id"]))
        event_ids = _loads(row.get("source_event_ids_json"), [])
        for event_id in event_ids if isinstance(event_ids, list) else []:
            topic_ids.update(evidence_topics_by_ref.get(str(event_id), set()))
        report_topics[report_id] = topic_ids
    return report_topics, {
        topic_id: {
            report_id
            for report_id, topic_ids in report_topics.items()
            if topic_id in topic_ids
        }
        for topic_id in {item for values in report_topics.values() for item in values}
    }


def _dry_run_link_plan(
    state: dict[str, list[dict[str, Any]]],
    topic_ids: set[str],
    quarantined_keys: set[tuple[str, str]],
) -> tuple[int, int, list[MigrationRecord]]:
    planned_records: list[MigrationRecord] = []
    linked_keys: set[tuple[str, str]] = set()
    planned_imports = 0

    def plan(
        table: str,
        row: dict[str, Any],
        topic_id: str,
        *,
        target_count: int = 1,
    ) -> None:
        nonlocal planned_imports
        key = (table, str(row["id"]))
        if key in quarantined_keys or topic_id not in topic_ids:
            return
        linked_keys.add(key)
        planned_imports += target_count
        planned_records.append(
            MigrationRecord(
                legacy_type=table,
                legacy_id=key[1],
                topic_id=topic_id,
                outcome="planned_import",
                reason=(
                    f"projects to {target_count} dossier objects"
                    if target_count > 1
                    else None
                ),
            )
        )

    documents_by_event = _group_by(state["source_documents"], "normalized_event_id")
    evidence_topics_by_ref: dict[str, set[str]] = {}
    for evidence in state["topic_evidence"]:
        topic_id = str(evidence.get("topic_id"))
        plan("topic_evidence", evidence, topic_id)
        evidence_topics_by_ref.setdefault(str(evidence["ref_id"]), set()).add(topic_id)
        for document in documents_by_event.get(str(evidence["ref_id"]), []):
            plan("source_documents", document, topic_id)

    for table in (
        "analysis_artifacts",
        "research_hypotheses",
        "forecast_items",
        "experiment_runs",
        "research_action_items",
    ):
        for row in state[table]:
            plan(table, row, str(row.get("topic_id")))

    for row in state["experiment_blueprints"]:
        plan(
            "experiment_blueprints",
            row,
            str(row.get("topic_id")),
            target_count=2,
        )

    report_topics, _ = _output_topics(
        state["report_outputs"], evidence_topics_by_ref
    )
    for output in state["report_outputs"]:
        for topic_id in report_topics.get(str(output["id"]), set()):
            plan("report_outputs", output, topic_id)

    for export in state["studyos_exports"]:
        report_output_id = str(export.get("report_output_id"))
        for topic_id in report_topics.get(report_output_id, set()):
            plan("studyos_exports", export, topic_id)

    skipped = 0
    for table, rows in state.items():
        if table == "research_topics":
            continue
        for row in rows:
            key = (table, str(row["id"]))
            if key in quarantined_keys or key in linked_keys:
                continue
            skipped += 1
            topic_id = str(row.get("topic_id")) if row.get("topic_id") else None
            reason = (
                "topic_id does not exist in legacy research_topics"
                if topic_id and topic_id not in topic_ids
                else "record cannot be linked to a legacy topic"
            )
            planned_records.append(
                MigrationRecord(
                    legacy_type=table,
                    legacy_id=key[1],
                    topic_id=topic_id,
                    outcome="planned_skip",
                    reason=reason,
                )
            )
    return planned_imports, skipped, planned_records


def _record(
    report: MigrationReport,
    *,
    legacy_type: str,
    legacy_id: str,
    topic_id: str | None,
    outcome: str,
    target_id: str | None = None,
    reason: str | None = None,
) -> None:
    report.records.append(
        MigrationRecord(
            legacy_type=legacy_type,
            legacy_id=legacy_id,
            topic_id=topic_id,
            outcome=outcome,
            target_id=target_id,
            reason=reason,
        )
    )


def _legacy_raw(table: str, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "legacy_type": table,
        "legacy_id": str(row["id"]),
        "legacy_row": _jsonable(row),
    }


def migrate_legacy_state(
    source_connection: Any,
    repository: DossierRepository,
    dry_run: bool = True,
) -> MigrationReport:
    state = _source_state(source_connection)
    source_counts = {table: len(rows) for table, rows in state.items()}
    target_before = repository.migration_inventory()
    source_sha256 = _source_digest(state)
    report = MigrationReport(
        dry_run=dry_run,
        source_counts=source_counts,
        target_counts_before=target_before,
        target_counts_after=dict(target_before),
        source_sha256=source_sha256,
        target_sha256=repository.migration_state_sha256(),
    )

    topics = state["research_topics"]
    topic_ids = {str(row["id"]) for row in topics}
    quarantined_keys: set[tuple[str, str]] = set()
    for table, rows in state.items():
        for row in rows:
            reason = _is_nonproduction(table, row)
            if reason is None:
                continue
            key = (table, str(row["id"]))
            quarantined_keys.add(key)
            report.quarantined += 1
            _record(
                report,
                legacy_type=table,
                legacy_id=key[1],
                topic_id=str(row.get("topic_id")) if row.get("topic_id") else None,
                outcome="quarantined",
                reason=reason,
            )

    for topic in topics:
        topic_id = str(topic["id"])
        existing = repository.get_by_legacy_ref("research_topic", topic_id)
        if existing is None:
            report.planned_dossiers += 1
            if dry_run:
                _record(
                    report,
                    legacy_type="research_topic",
                    legacy_id=topic_id,
                    topic_id=topic_id,
                    outcome="planned",
                    target_id=repository.legacy_dossier_id(
                        "research_topic", topic_id
                    ),
                )
        else:
            report.existing_dossiers += 1
            _record(
                report,
                legacy_type="research_topic",
                legacy_id=topic_id,
                topic_id=topic_id,
                outcome="existing",
                target_id=existing.id,
            )

    if dry_run:
        (
            report.planned_imports,
            report.planned_skipped,
            planned_records,
        ) = _dry_run_link_plan(state, topic_ids, quarantined_keys)
        report.records.extend(planned_records)
        return report

    evidence_by_topic = _group_by(state["topic_evidence"], "topic_id")
    documents_by_event = _group_by(state["source_documents"], "normalized_event_id")
    analyses_by_topic = _group_by(state["analysis_artifacts"], "topic_id")
    hypotheses_by_topic = _group_by(state["research_hypotheses"], "topic_id")
    forecasts_by_topic = _group_by(state["forecast_items"], "topic_id")
    blueprints_by_topic = _group_by(state["experiment_blueprints"], "topic_id")
    experiments_by_topic = _group_by(state["experiment_runs"], "topic_id")
    actions_by_topic = _group_by(state["research_action_items"], "topic_id")

    evidence_topics_by_ref: dict[str, set[str]] = {}
    for row in state["topic_evidence"]:
        evidence_topics_by_ref.setdefault(str(row["ref_id"]), set()).add(
            str(row["topic_id"])
        )
    report_topics, reports_by_topic = _output_topics(
        state["report_outputs"], evidence_topics_by_ref
    )
    reports_by_id = {str(row["id"]): row for row in state["report_outputs"]}
    exports_by_topic: dict[str, list[dict[str, Any]]] = {}
    for export in state["studyos_exports"]:
        report_output_id = export.get("report_output_id")
        for topic_id in report_topics.get(str(report_output_id), set()):
            exports_by_topic.setdefault(topic_id, []).append(export)

    service = DossierService(
        repository,
        actor_type="migration",
        actor_id="legacy_research_state_v1",
    )

    for topic in topics:
        topic_id = str(topic["id"])
        dossier = repository.get_by_legacy_ref("research_topic", topic_id)
        topic_created = dossier is None
        try:
            if dossier is None:
                raw = _loads(topic.get("raw_json"), {})
                raw = raw if isinstance(raw, dict) else {}
                title = str(topic.get("title") or topic_id)
                thesis = str(
                    raw.get("thesis")
                    or raw.get("rationale")
                    or raw.get("summary")
                    or f"Preserve and re-evaluate legacy research topic: {title}."
                )
                dossier = repository.create(
                    ResearchDossier(
                        id=repository.legacy_dossier_id("research_topic", topic_id),
                        slug=_slug(title, topic_id),
                        title=title,
                        thesis=thesis,
                        status=DossierStatus.CANDIDATE,
                        maturity="legacy_import",
                        priority=str(topic.get("priority") or "p1"),
                        privacy_scope="private",
                        primary_topic_id=topic_id,
                        version=1,
                        created_at=str(topic.get("created_at")),
                        updated_at=str(topic.get("updated_at")),
                        raw={
                            "legacy_refs": [
                                {"type": "research_topic", "id": topic_id}
                            ],
                            "legacy_topic": _jsonable(topic),
                        },
                    )
                )
                repository.append_event(
                    dossier.id,
                    event_type="dossier.migrated_from_legacy_topic",
                    actor_type="migration",
                    actor_id="legacy_research_state_v1",
                    payload={"legacy_type": "research_topic", "legacy_id": topic_id},
                )
                report.migrated_dossiers += 1
                report.imported += 1
                _record(
                    report,
                    legacy_type="research_topic",
                    legacy_id=topic_id,
                    topic_id=topic_id,
                    outcome="imported",
                    target_id=dossier.id,
                )
            assert dossier is not None
        except Exception as exc:
            report.failed += 1
            _record(
                report,
                legacy_type="research_topic",
                legacy_id=topic_id,
                topic_id=topic_id,
                outcome="failed",
                reason=f"{type(exc).__name__}: {exc}",
            )
            continue

        imported_for_topic = 0
        legacy_evidence_lookup: dict[str, str] = {}

        def attach(
            table: str,
            row: dict[str, Any],
            *,
            evidence_type: str,
            relation_type: str,
            claim_type: str,
            confidence: float = 1.0,
            source_document_id: str | None = None,
        ) -> None:
            nonlocal imported_for_topic
            legacy_id = str(row["id"])
            if (table, legacy_id) in quarantined_keys:
                return
            evidence_id = _legacy_evidence_id(table, legacy_id)
            existing = repository.get_evidence_by_key(
                dossier.id, evidence_id, relation_type
            )
            if existing is not None:
                report.deduplicated += 1
                _record(
                    report,
                    legacy_type=table,
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="deduplicated",
                    target_id=existing.id,
                )
                return
            try:
                stored = service.attach_evidence(
                    dossier.id,
                    evidence_id=evidence_id,
                    evidence_type=evidence_type,
                    ref_type=table,
                    ref_id=legacy_id,
                    relation_type=relation_type,
                    claim_type=claim_type,
                    confidence=confidence,
                    privacy_scope=str(
                        row.get("privacy_level")
                        or row.get("privacy_scope")
                        or "private"
                    ),
                    source_document_id=source_document_id,
                    raw=_legacy_raw(table, row),
                )
                report.imported += 1
                imported_for_topic += 1
                _record(
                    report,
                    legacy_type=table,
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="imported",
                    target_id=stored.id,
                )
            except Exception as exc:
                report.failed += 1
                _record(
                    report,
                    legacy_type=table,
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="failed",
                    reason=f"{type(exc).__name__}: {exc}",
                )

        for evidence in evidence_by_topic.get(topic_id, []):
            evidence_id = str(evidence["id"])
            mapped_id = _legacy_evidence_id("topic_evidence", evidence_id)
            legacy_evidence_lookup[evidence_id] = mapped_id
            legacy_evidence_lookup[str(evidence["ref_id"])] = mapped_id
            attach(
                "topic_evidence",
                evidence,
                evidence_type=str(evidence["evidence_type"]),
                relation_type="legacy_topic_evidence",
                claim_type=str(evidence.get("layer") or "fact"),
                confidence=_normalize_confidence(evidence.get("strength")),
            )
            for document in documents_by_event.get(str(evidence["ref_id"]), []):
                attach(
                    "source_documents",
                    document,
                    evidence_type="source_document",
                    relation_type="legacy_source_document",
                    claim_type="fact",
                    source_document_id=str(document["id"]),
                )

        for analysis in analyses_by_topic.get(topic_id, []):
            attach(
                "analysis_artifacts",
                analysis,
                evidence_type="analysis_artifact",
                relation_type="legacy_analysis",
                claim_type="inference",
            )

        existing_hypothesis_ids = {
            item.id for item in repository.list_hypotheses(dossier.id)
        }
        for hypothesis in hypotheses_by_topic.get(topic_id, []):
            legacy_id = str(hypothesis["id"])
            target_id = _stable_id("dossier_hypothesis", "research_hypothesis", legacy_id)
            if target_id in existing_hypothesis_ids:
                report.deduplicated += 1
                _record(
                    report,
                    legacy_type="research_hypotheses",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="deduplicated",
                    target_id=target_id,
                )
                continue
            raw_hypothesis = _loads(hypothesis.get("hypothesis_json"), {})
            raw_hypothesis = (
                raw_hypothesis if isinstance(raw_hypothesis, dict) else {}
            )
            legacy_evidence_ids = _loads(
                hypothesis.get("evidence_ids_json"), []
            )
            evidence_ids = tuple(
                legacy_evidence_lookup[item]
                for item in map(str, legacy_evidence_ids)
                if item in legacy_evidence_lookup
            )
            try:
                stored = repository.add_hypothesis(
                    DossierHypothesis(
                        id=target_id,
                        dossier_id=dossier.id,
                        question_id=None,
                        title=str(hypothesis["title"]),
                        statement=str(
                            raw_hypothesis.get("statement") or hypothesis["title"]
                        ),
                        status=str(hypothesis.get("status") or "candidate"),
                        confidence=_normalize_confidence(
                            hypothesis.get("confidence")
                        ),
                        falsification_criteria=str(
                            raw_hypothesis.get("falsification_criteria")
                            or "Legacy record did not specify falsification criteria."
                        ),
                        evidence_ids=evidence_ids,
                        version=1,
                        created_at=str(hypothesis["created_at"]),
                        updated_at=str(hypothesis["updated_at"]),
                        raw=_legacy_raw("research_hypotheses", hypothesis),
                    )
                )
                existing_hypothesis_ids.add(stored.id)
                report.imported += 1
                imported_for_topic += 1
                _record(
                    report,
                    legacy_type="research_hypotheses",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="imported",
                    target_id=stored.id,
                )
            except Exception as exc:
                report.failed += 1
                _record(
                    report,
                    legacy_type="research_hypotheses",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="failed",
                    reason=f"{type(exc).__name__}: {exc}",
                )

        existing_forecast_ids = {
            item.id for item in repository.list_forecasts(dossier.id)
        }
        for forecast in forecasts_by_topic.get(topic_id, []):
            legacy_id = str(forecast["id"])
            target_id = _stable_id("dossier_forecast", "forecast_item", legacy_id)
            if target_id in existing_forecast_ids:
                report.deduplicated += 1
                _record(
                    report,
                    legacy_type="forecast_items",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="deduplicated",
                    target_id=target_id,
                )
                continue
            raw_forecast = _loads(forecast.get("raw_json"), {})
            raw_forecast = raw_forecast if isinstance(raw_forecast, dict) else {}
            try:
                stored = repository.add_forecast(
                    DossierForecast(
                        id=target_id,
                        dossier_id=dossier.id,
                        hypothesis_id=None,
                        title=str(forecast["title"]),
                        forecast_text=str(forecast["forecast_text"]),
                        horizon=str(forecast["horizon"]),
                        status=str(forecast.get("status") or "watching"),
                        confidence=_normalize_confidence(
                            forecast.get("confidence")
                        ),
                        trigger_conditions=tuple(
                            _loads(forecast.get("trigger_conditions_json"), [])
                        ),
                        disconfirming_conditions=tuple(
                            raw_forecast.get("disconfirming_conditions", [])
                        ),
                        evidence_ids=(),
                        version=1,
                        created_at=str(forecast["created_at"]),
                        updated_at=str(forecast["updated_at"]),
                        raw=_legacy_raw("forecast_items", forecast),
                    )
                )
                existing_forecast_ids.add(stored.id)
                report.imported += 1
                imported_for_topic += 1
                _record(
                    report,
                    legacy_type="forecast_items",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="imported",
                    target_id=stored.id,
                )
            except Exception as exc:
                report.failed += 1
                _record(
                    report,
                    legacy_type="forecast_items",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="failed",
                    reason=f"{type(exc).__name__}: {exc}",
                )

        existing_action_ids = {item.id for item in repository.list_actions(dossier.id)}
        for blueprint in blueprints_by_topic.get(topic_id, []):
            legacy_id = str(blueprint["id"])
            attach(
                "experiment_blueprints",
                blueprint,
                evidence_type="experiment_blueprint",
                relation_type="legacy_experiment_blueprint",
                claim_type="proposal",
            )
            target_id = _stable_id(
                "dossier_action", "experiment_blueprint", legacy_id
            )
            if target_id in existing_action_ids:
                report.deduplicated += 1
                _record(
                    report,
                    legacy_type="experiment_blueprints",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="deduplicated",
                    target_id=target_id,
                )
                continue
            raw_blueprint = _loads(blueprint.get("blueprint_json"), {})
            raw_blueprint = raw_blueprint if isinstance(raw_blueprint, dict) else {}
            criteria = list(raw_blueprint.get("success_criteria", []))
            for value in (
                blueprint.get("evaluation_metric"),
                blueprint.get("falsification_criteria"),
            ):
                if value:
                    criteria.append(str(value))
            try:
                stored = repository.add_action(
                    DossierAction(
                        id=target_id,
                        dossier_id=dossier.id,
                        action_type="experiment_blueprint",
                        status=str(blueprint.get("status") or "candidate"),
                        priority=str(blueprint.get("tier") or "p1"),
                        objective=str(blueprint["title"]),
                        target_ref_type="experiment_blueprints",
                        target_ref_id=legacy_id,
                        assigned_agent_id=None,
                        privacy_scope="private",
                        success_criteria=tuple(dict.fromkeys(criteria)),
                        due_at=None,
                        version=1,
                        created_at=str(blueprint["created_at"]),
                        updated_at=str(blueprint["updated_at"]),
                        raw=_legacy_raw("experiment_blueprints", blueprint),
                    )
                )
                existing_action_ids.add(stored.id)
                report.imported += 1
                imported_for_topic += 1
                _record(
                    report,
                    legacy_type="experiment_blueprints",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="imported_action",
                    target_id=stored.id,
                )
            except Exception as exc:
                report.failed += 1
                _record(
                    report,
                    legacy_type="experiment_blueprints",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="failed",
                    reason=f"{type(exc).__name__}: {exc}",
                )

        for experiment in experiments_by_topic.get(topic_id, []):
            attach(
                "experiment_runs",
                experiment,
                evidence_type="experiment_run",
                relation_type="legacy_experiment_run",
                claim_type="experiment_result",
            )

        for action in actions_by_topic.get(topic_id, []):
            legacy_id = str(action["id"])
            target_id = _stable_id("dossier_action", "research_action_item", legacy_id)
            if target_id in existing_action_ids:
                report.deduplicated += 1
                _record(
                    report,
                    legacy_type="research_action_items",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="deduplicated",
                    target_id=target_id,
                )
                continue
            raw_action = _loads(action.get("action_json"), {})
            raw_action = raw_action if isinstance(raw_action, dict) else {}
            try:
                stored = repository.add_action(
                    DossierAction(
                        id=target_id,
                        dossier_id=dossier.id,
                        action_type=str(action["action_type"]),
                        status=str(action["status"]),
                        priority=str(action.get("priority") or "p1"),
                        objective=str(
                            raw_action.get("objective")
                            or raw_action.get("title")
                            or action["action_type"]
                        ),
                        target_ref_type=(
                            str(action["target_ref_type"])
                            if action.get("target_ref_type") is not None
                            else None
                        ),
                        target_ref_id=(
                            str(action["target_ref_id"])
                            if action.get("target_ref_id") is not None
                            else None
                        ),
                        assigned_agent_id=None,
                        privacy_scope="private",
                        success_criteria=tuple(
                            raw_action.get("success_criteria", [])
                        ),
                        due_at=None,
                        version=1,
                        created_at=str(action["created_at"]),
                        updated_at=str(action["updated_at"]),
                        raw=_legacy_raw("research_action_items", action),
                    )
                )
                existing_action_ids.add(stored.id)
                report.imported += 1
                imported_for_topic += 1
                _record(
                    report,
                    legacy_type="research_action_items",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="imported",
                    target_id=stored.id,
                )
            except Exception as exc:
                report.failed += 1
                _record(
                    report,
                    legacy_type="research_action_items",
                    legacy_id=legacy_id,
                    topic_id=topic_id,
                    outcome="failed",
                    reason=f"{type(exc).__name__}: {exc}",
                )

        for report_id in reports_by_topic.get(topic_id, set()):
            output = reports_by_id[report_id]
            attach(
                "report_outputs",
                output,
                evidence_type="report_output",
                relation_type="legacy_output",
                claim_type="rendered_output",
            )

        for export in exports_by_topic.get(topic_id, []):
            attach(
                "studyos_exports",
                export,
                evidence_type="studyos_export",
                relation_type="legacy_output",
                claim_type="rendered_output",
            )

        if imported_for_topic or topic_created:
            repository.append_event(
                dossier.id,
                event_type="dossier.legacy_state_imported",
                actor_type="migration",
                actor_id="legacy_research_state_v1",
                payload={
                    "legacy_topic_id": topic_id,
                    "imported_record_count": imported_for_topic,
                    "source_sha256": source_sha256,
                },
            )

    linked_legacy_ids = {
        (record.legacy_type, record.legacy_id)
        for record in report.records
        if record.outcome
        in {"imported", "imported_action", "deduplicated", "quarantined", "failed"}
    }
    for table, rows in state.items():
        if table == "research_topics":
            continue
        for row in rows:
            key = (table, str(row["id"]))
            if key in linked_legacy_ids or key in quarantined_keys:
                continue
            topic_id = str(row.get("topic_id")) if row.get("topic_id") else None
            if topic_id and topic_id not in topic_ids:
                reason = "topic_id does not exist in legacy research_topics"
            else:
                reason = "record could not be linked to a dossier"
            report.skipped += 1
            _record(
                report,
                legacy_type=table,
                legacy_id=key[1],
                topic_id=topic_id,
                outcome="skipped",
                reason=reason,
            )

    report.target_counts_after = repository.migration_inventory()
    report.target_sha256 = repository.migration_state_sha256()
    return report
