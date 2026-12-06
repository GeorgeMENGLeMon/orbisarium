from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from getinfo.runtime.profile import RuntimeProfile
from getinfo.storage.sqlite_capsule import init_sqlite


def runtime_state_db_path(profile: RuntimeProfile) -> Path | None:
    """Return the long-lived SQLite runtime state DB path, if enabled.

    The per-run `run.sqlite` capsule remains the inspectable artifact for each
    run. This DB is the lightweight SQLite-first continuity layer used when a
    deployment has not yet wired the contract runner to Postgres.
    """

    if os.environ.get("GETINFO_DISABLE_RUNTIME_STATE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return None
    explicit = os.environ.get("GETINFO_RUNTIME_STATE_DB")
    if explicit:
        return Path(explicit).expanduser().resolve()
    if profile.runtime_state_db:
        return Path(profile.runtime_state_db).expanduser().resolve()
    if profile.capabilities.get("systemd_timers", False):
        return (profile.paths["data"] / "runtime.sqlite").resolve()
    return None


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type='table'
          AND name NOT LIKE 'sqlite_%'
        ORDER BY rowid
        """
    ).fetchall()
    return [str(row[0]) for row in rows]


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({_quote_identifier(table)})").fetchall()
    return [str(row[1]) for row in rows]


def _table_primary_key_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({_quote_identifier(table)})").fetchall()
    return [
        str(row[1])
        for row in sorted(rows, key=lambda item: int(item[5] or 0))
        if int(row[5] or 0) > 0
    ]


_FRESHNESS_COLUMNS = (
    "updated_at",
    "finished_at",
    "completed_at",
    "resolved_at",
    "fetched_at",
    "created_at",
    "started_at",
)


def _timestamp_order(value: Any) -> float | None:
    if value is None or not str(value).strip():
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, OSError):
        return None


def _copy_table(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    table: str,
    *,
    where_sql: str = "",
    params: Sequence[Any] = (),
    preserve_newer_target: bool = False,
) -> tuple[int, int]:
    src_cols = _table_columns(src, table)
    dst_cols = set(_table_columns(dst, table))
    cols = [col for col in src_cols if col in dst_cols]
    if not cols:
        return 0, 0
    col_sql = ", ".join(_quote_identifier(col) for col in cols)
    placeholders = ", ".join("?" for _ in cols)
    where = f" WHERE {where_sql}" if where_sql else ""
    rows = src.execute(
        f"SELECT {col_sql} FROM {_quote_identifier(table)}{where}",
        tuple(params),
    ).fetchall()
    if not rows:
        return 0, 0
    stale_rows_skipped = 0
    if preserve_newer_target:
        primary_key = [
            column
            for column in _table_primary_key_columns(dst, table)
            if column in cols
        ]
        freshness_column = next(
            (column for column in _FRESHNESS_COLUMNS if column in cols),
            None,
        )
        if primary_key and freshness_column:
            selected = [*primary_key, freshness_column]
            selected_sql = ", ".join(_quote_identifier(column) for column in selected)
            target_rows = dst.execute(
                f"SELECT {selected_sql} FROM {_quote_identifier(table)}"
            ).fetchall()
            target_freshness = {
                tuple(row[index] for index in range(len(primary_key))): _timestamp_order(
                    row[len(primary_key)]
                )
                for row in target_rows
            }
            column_indexes = {column: cols.index(column) for column in selected}
            filtered_rows = []
            for row in rows:
                key = tuple(row[column_indexes[column]] for column in primary_key)
                source_order = _timestamp_order(row[column_indexes[freshness_column]])
                target_order = target_freshness.get(key)
                if target_order is not None and (
                    source_order is None or target_order > source_order
                ):
                    stale_rows_skipped += 1
                    continue
                filtered_rows.append(row)
            rows = filtered_rows
    if not rows:
        return 0, stale_rows_skipped
    dst.executemany(
        f"INSERT OR REPLACE INTO {_quote_identifier(table)} ({col_sql}) VALUES ({placeholders})",
        [tuple(row) for row in rows],
    )
    return len(rows), stale_rows_skipped


def _string_ids(values: Any) -> set[str]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        return set()
    return {str(value).strip() for value in values if str(value).strip()}


def _in_filter(column: str, values: Iterable[str]) -> tuple[str, tuple[str, ...]]:
    ordered = tuple(sorted(set(values)))
    if not ordered:
        return "0", ()
    placeholders = ", ".join("?" for _ in ordered)
    return f"{_quote_identifier(column)} IN ({placeholders})", ordered


def _or_filters(*filters: tuple[str, Sequence[Any]]) -> tuple[str, tuple[Any, ...]]:
    usable = [(sql, tuple(params)) for sql, params in filters if sql and sql != "0"]
    if not usable:
        return "0", ()
    return " OR ".join(f"({sql})" for sql, _ in usable), tuple(
        value for _, params in usable for value in params
    )


def _select_ids(
    conn: sqlite3.Connection,
    table: str,
    id_column: str,
    where_sql: str,
    params: Sequence[Any] = (),
) -> set[str]:
    if where_sql == "0":
        return set()
    rows = conn.execute(
        f"SELECT {_quote_identifier(id_column)} FROM {_quote_identifier(table)} "
        f"WHERE {where_sql}",
        tuple(params),
    ).fetchall()
    return {str(row[0]) for row in rows if row[0] is not None and str(row[0]).strip()}


def _existing_ids(
    conn: sqlite3.Connection,
    table: str,
    values: Iterable[str],
    *,
    id_column: str = "id",
) -> set[str]:
    where, params = _in_filter(id_column, values)
    return _select_ids(conn, table, id_column, where, params)


def _projected_filters(
    conn: sqlite3.Connection,
    projection: Mapping[str, Any],
) -> tuple[dict[str, tuple[str, tuple[Any, ...]]], dict[str, list[str]]]:
    """Build a bounded, dependency-aware view of long-lived SQLite state.

    A run capsule is a replay package for one investigation, not a clone of the
    whole production history. The projection keeps selected topic/source/lens
    context and follows the concrete evidence dependencies needed by the
    pipeline. Tables not listed here are deliberately omitted in projected mode.
    """

    topic_ids = _string_ids(projection.get("topic_ids"))
    source_ids = _string_ids(projection.get("source_ids"))
    lens_ids = _string_ids(projection.get("lens_ids"))
    if not (topic_ids or source_ids or lens_ids):
        raise ValueError("projected runtime-state import requires topic_ids, source_ids, or lens_ids")
    requested_topic_ids = set(topic_ids)
    requested_source_ids = set(source_ids)
    requested_lens_ids = set(lens_ids)
    # Only explicitly selected sources (and the expert-corpus sources selected
    # below) are allowed to contribute their full event history. A source
    # reached indirectly through topic_evidence may be a shared system source
    # such as src_deep_research_agent; fanning out by that source_id would pull
    # unrelated topics into the run capsule.
    full_history_source_ids = set(source_ids)

    filters: dict[str, tuple[str, tuple[Any, ...]]] = {}

    topic_filter = _in_filter("topic_id", topic_ids)
    topic_id_filter = _in_filter("id", topic_ids)
    filters["research_topics"] = topic_id_filter
    filters["topic_evidence"] = topic_filter
    filters["topic_timeline"] = topic_filter

    topic_refs: set[str] = set()
    if topic_ids:
        where, params = topic_filter
        rows = conn.execute(
            "SELECT ref_id, source_id FROM topic_evidence WHERE " + where,
            params,
        ).fetchall()
        topic_refs.update(str(row[0]) for row in rows if row[0])
        source_ids.update(str(row[1]) for row in rows if row[1])

    expert_filter = _in_filter("lens_id", lens_ids)
    filters["expert_corpus_documents"] = expert_filter
    filters["expert_idea_signatures"] = expert_filter
    person_ids: set[str] = set()
    if lens_ids:
        where, params = expert_filter
        rows = conn.execute(
            "SELECT source_person_id, source_id, text_chunk_ref "
            "FROM expert_corpus_documents WHERE " + where,
            params,
        ).fetchall()
        person_ids.update(str(row[0]) for row in rows if row[0])
        expert_source_ids = {str(row[1]) for row in rows if row[1]}
        source_ids.update(expert_source_ids)
        full_history_source_ids.update(expert_source_ids)
        topic_refs.update(str(row[2]) for row in rows if row[2])

    source_id_filter = _in_filter("id", source_ids)
    source_filter = _in_filter("source_id", source_ids)
    history_source_filter = _in_filter("source_id", full_history_source_ids)
    filters["sources"] = source_id_filter
    filters["source_health"] = source_filter
    filters["raw_events"] = history_source_filter
    filters["personal_feed_snapshots"] = history_source_filter
    filters["personal_feed_items"] = history_source_filter
    filters["source_universe_sources"] = source_id_filter
    filters["source_universe_channels"] = source_filter
    filters["source_identity_evidence"] = source_filter
    filters["source_quality_assessments"] = source_filter
    filters["source_capture_receipts_v2"] = history_source_filter
    filters["source_document_records_v2"] = history_source_filter

    raw_ids = _select_ids(conn, "raw_events", "id", *history_source_filter)
    normalized_ref_ids = _existing_ids(conn, "normalized_events", topic_refs)
    normalized_from_raw = _select_ids(
        conn,
        "normalized_events",
        "id",
        *_in_filter("raw_event_id", raw_ids),
    )
    normalized_ids = normalized_ref_ids | normalized_from_raw
    normalized_filter = _in_filter("id", normalized_ids)
    raw_ids.update(
        _select_ids(
            conn,
            "normalized_events",
            "raw_event_id",
            *normalized_filter,
        )
    )
    raw_id_filter = _in_filter("id", raw_ids)
    filters["raw_events"] = _or_filters(history_source_filter, raw_id_filter)
    filters["normalized_events"] = normalized_filter

    dossier_where = _in_filter("primary_topic_id", topic_ids)
    dossier_ids = _select_ids(conn, "research_dossiers", "id", *dossier_where)
    dossier_filter = _in_filter("dossier_id", dossier_ids)
    filters["research_dossiers"] = dossier_where
    for table in (
        "dossier_evidence",
        "dossier_questions",
        "dossier_claims",
        "dossier_hypotheses",
        "dossier_forecasts",
        "dossier_actions",
        "dossier_events",
        "dossier_snapshots",
    ):
        filters[table] = dossier_filter

    dossier_document_ids = _select_ids(
        conn,
        "dossier_evidence",
        "source_document_id",
        *dossier_filter,
    )
    dossier_chunk_ids = _select_ids(
        conn,
        "dossier_evidence",
        "document_chunk_id",
        *dossier_filter,
    )
    document_ref_ids = _existing_ids(conn, "source_documents", topic_refs)
    document_from_events = _select_ids(
        conn,
        "source_documents",
        "id",
        *_or_filters(
            _in_filter("normalized_event_id", normalized_ids),
            _in_filter("raw_event_id", raw_ids),
        ),
    )
    document_ids = dossier_document_ids | document_ref_ids | document_from_events
    if dossier_chunk_ids:
        document_ids.update(
            _select_ids(
                conn,
                "document_chunks",
                "document_id",
                *_in_filter("id", dossier_chunk_ids),
            )
        )
    document_filter = _in_filter("document_id", document_ids)
    document_id_filter = _in_filter("id", document_ids)
    filters["source_documents"] = document_id_filter
    filters["document_blocks"] = document_filter
    filters["document_chunks"] = document_filter
    filters["evidence_spans"] = document_filter

    chunk_ids = _select_ids(conn, "document_chunks", "id", *document_filter) | dossier_chunk_ids
    block_ids = _select_ids(conn, "document_blocks", "id", *document_filter)
    evidence_span_ids = _select_ids(conn, "evidence_spans", "id", *document_filter)
    artifact_ids = _select_ids(
        conn,
        "source_documents",
        "original_artifact_id",
        *document_id_filter,
    )
    artifact_filter = _or_filters(
        _in_filter("id", artifact_ids),
        _in_filter("raw_event_id", raw_ids),
    )
    filters["artifacts"] = artifact_filter

    event_filter = _in_filter("event_id", normalized_ids)
    filters["event_entities"] = event_filter
    entity_ids = _select_ids(conn, "event_entities", "entity_id", *event_filter)
    entity_id_filter = _in_filter("id", entity_ids)
    entity_filter = _in_filter("entity_id", entity_ids)
    filters["entities"] = entity_id_filter
    filters["entity_aliases"] = entity_filter
    filters["entity_channels"] = entity_filter
    filters["entity_profiles_v2"] = _in_filter("entity_id", entity_ids)
    filters["entity_profile_channels_v2"] = entity_filter
    filters["entity_profile_claims_v2"] = entity_filter
    filters["entity_edges"] = _or_filters(
        _in_filter("from_entity_id", entity_ids),
        _in_filter("to_entity_id", entity_ids),
    )

    filters["people"] = _in_filter("id", person_ids)
    filters["person_channels"] = _in_filter("parent_person_id", person_ids)
    filters["person_edges"] = _or_filters(
        _in_filter("from_person_id", person_ids),
        _in_filter("to_person_id", person_ids),
    )

    filters["signal_events"] = _in_filter("normalized_event_id", normalized_ids)
    reference_ids = (
        topic_refs
        | source_ids
        | raw_ids
        | normalized_ids
        | document_ids
        | chunk_ids
        | block_ids
        | evidence_span_ids
        | entity_ids
        | person_ids
    )
    candidate_filter = _in_filter("ref_id", reference_ids)
    filters["candidate_items"] = candidate_filter
    candidate_ids = _select_ids(conn, "candidate_items", "id", *candidate_filter)
    filters["signal_scores"] = _in_filter("candidate_id", candidate_ids)
    filters["user_feedback"] = _in_filter("target_id", reference_ids | candidate_ids)

    media_owner_ids = reference_ids | artifact_ids | candidate_ids
    filters["media_assets"] = _in_filter("owner_id", media_owner_ids)
    snapshot_ids = _select_ids(
        conn,
        "personal_feed_snapshots",
        "id",
        *history_source_filter,
    )
    feed_item_ids = _select_ids(
        conn,
        "personal_feed_items",
        "id",
        *_in_filter("snapshot_id", snapshot_ids),
    )
    filters["personal_feed_item_details"] = _in_filter("feed_item_id", feed_item_ids)

    for table in (
        "research_hypotheses",
        "research_ideas",
        "experiment_blueprints",
        "exploration_tasks",
        "forecast_items",
        "hypothesis_portfolio_items",
        "research_action_items",
    ):
        filters[table] = topic_filter
    filters["method_patterns"] = _or_filters(topic_filter, ("topic_id IS NULL", ()))
    idea_ids = _select_ids(conn, "research_ideas", "id", *topic_filter)
    filters["idea_edges"] = _in_filter("from_idea_id", idea_ids)

    task_ids = _select_ids(conn, "exploration_tasks", "id", *topic_filter)
    filters["exploration_runs"] = _or_filters(
        topic_filter,
        _in_filter("task_id", task_ids),
    )
    filters["experiment_runs"] = topic_filter
    experiment_run_ids = _select_ids(conn, "experiment_runs", "id", *topic_filter)
    filters["experiment_artifacts"] = _in_filter("experiment_run_id", experiment_run_ids)
    filters["result_evaluations"] = _in_filter("experiment_run_id", experiment_run_ids)
    filters["experiment_decisions"] = _in_filter("experiment_run_id", experiment_run_ids)

    analysis_run_ids: set[str] = set()
    for table in ("analysis_rounds", "analysis_findings", "analysis_artifacts"):
        analysis_run_ids.update(_select_ids(conn, table, "analysis_run_id", *topic_filter))
        filters[table] = topic_filter
    filters["analysis_runs"] = _in_filter("id", analysis_run_ids)
    analysis_artifact_ids = _select_ids(conn, "analysis_artifacts", "id", *topic_filter)
    filters["analysis_artifact_derivations"] = _or_filters(
        topic_filter,
        _in_filter("source_artifact_id", analysis_artifact_ids),
    )

    filters["publications"] = _or_filters(
        _in_filter("id", topic_refs),
        _in_filter("entity_id", entity_ids),
    )
    for table in ("projects", "organizations"):
        filters[table] = _in_filter("entity_id", entity_ids)
    filters["labs"] = _or_filters(
        _in_filter("entity_id", entity_ids),
        _in_filter("parent_org_entity_id", entity_ids),
    )

    source_record_ids = _select_ids(
        conn,
        "source_document_records_v2",
        "id",
        *history_source_filter,
    )
    filters["source_document_versions_v2"] = _in_filter("document_id", source_record_ids)
    version_ids = _select_ids(
        conn,
        "source_document_versions_v2",
        "id",
        *_in_filter("document_id", source_record_ids),
    )
    filters["source_document_representations_v2"] = _in_filter("document_id", source_record_ids)
    filters["source_passage_anchors_v2"] = _or_filters(
        _in_filter("document_id", source_record_ids),
        _in_filter("version_id", version_ids),
    )
    filters["source_identity_aliases_v2"] = _in_filter("canonical_source_id", source_ids)
    filters["source_discovery_candidates_v2"] = _or_filters(
        _in_filter("parent_entity_id", entity_ids),
        _in_filter("target_entity_id", entity_ids),
    )
    filters["source_coverage_snapshots_v2"] = (
        "id = (SELECT id FROM source_coverage_snapshots_v2 ORDER BY generated_at DESC LIMIT 1)",
        (),
    )

    neuron_refs = reference_ids | idea_ids | task_ids | dossier_ids
    filters["information_neurons"] = _in_filter("ref_id", neuron_refs)
    neuron_ids = _select_ids(conn, "information_neurons", "id", *filters["information_neurons"])
    filters["information_synapses"] = _or_filters(
        _in_filter("from_neuron_id", neuron_ids),
        _in_filter("to_neuron_id", neuron_ids),
    )

    # Small global control/evolution tables carry policies and prior measured
    # baselines, not bulk source text. Keeping them preserves autoresearch
    # continuity without cloning the historical evidence lake.
    for table in (
        "schema_migrations",
        "content_products",
        "autoresearch_metric_observations",
        "autoresearch_baselines",
        "recommended_autoresearch_tasks",
        "autoresearch_mutation_proposals",
        "autoresearch_patch_plans",
        "autoresearch_patch_bundles",
        "autoresearch_patch_executions",
        "autoresearch_candidate_patch_runs",
        "autoresearch_candidate_patch_evaluations",
        "autoresearch_candidate_patch_execution_results",
        "skill_candidates",
        "skill_evaluations",
        "promotion_notes",
    ):
        filters[table] = ("", ())

    normalized_projection = {
        "topic_ids": sorted(requested_topic_ids),
        "source_ids": sorted(requested_source_ids),
        "lens_ids": sorted(requested_lens_ids),
        "expanded_source_ids": sorted(source_ids),
        "full_history_source_ids": sorted(full_history_source_ids),
        "dossier_ids": sorted(dossier_ids),
        "derived_counts": {
            "raw_events": len(raw_ids),
            "normalized_events": len(normalized_ids),
            "documents": len(document_ids),
            "chunks": len(chunk_ids),
            "entities": len(entity_ids),
            "people": len(person_ids),
            "candidates": len(candidate_ids),
            "exploration_tasks": len(task_ids),
        },
    }
    return filters, normalized_projection


def sync_sqlite_state_projected(
    *,
    source_db: str | Path,
    target_db: str | Path,
    projection: Mapping[str, Any],
) -> dict[str, Any]:
    source = Path(source_db).expanduser().resolve()
    target = Path(target_db).expanduser().resolve()
    init_sqlite(target)
    if not source.exists():
        init_sqlite(source)
    copied: dict[str, int] = {}
    skipped: list[str] = []
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.row_factory = sqlite3.Row
        target_tables = set(_table_names(dst))
        filters, normalized_projection = _projected_filters(src, projection)
        for table in _table_names(src):
            if table not in target_tables:
                continue
            selected_filter = filters.get(table)
            if selected_filter is None:
                skipped.append(table)
                continue
            where_sql, params = selected_filter
            count, _ = _copy_table(
                src,
                dst,
                table,
                where_sql=where_sql,
                params=params,
            )
            if count:
                copied[table] = count
        dst.commit()
    return {
        "status": "pass",
        "mode": "projected",
        "source_db": str(source),
        "target_db": str(target),
        "source_size_bytes": source.stat().st_size,
        "target_size_bytes": target.stat().st_size,
        "table_count": len(copied),
        "row_count": sum(copied.values()),
        "tables": copied,
        "skipped_tables": sorted(skipped),
        "projection": normalized_projection,
    }


def sync_sqlite_state(
    *,
    source_db: str | Path,
    target_db: str | Path,
    preserve_newer_target: bool = False,
) -> dict[str, Any]:
    source = Path(source_db).expanduser().resolve()
    target = Path(target_db).expanduser().resolve()
    init_sqlite(target)
    if not source.exists():
        init_sqlite(source)
    copied: dict[str, int] = {}
    stale_rows_skipped: dict[str, int] = {}
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.row_factory = sqlite3.Row
        target_tables = set(_table_names(dst))
        for table in _table_names(src):
            if table not in target_tables:
                continue
            count, skipped = _copy_table(
                src,
                dst,
                table,
                preserve_newer_target=preserve_newer_target,
            )
            if count:
                copied[table] = count
            if skipped:
                stale_rows_skipped[table] = skipped
        dst.commit()
    return {
        "status": "pass",
        "source_db": str(source),
        "target_db": str(target),
        "table_count": len(copied),
        "row_count": sum(copied.values()),
        "tables": copied,
        "stale_rows_skipped": stale_rows_skipped,
    }


def import_runtime_state_to_capsule(
    *,
    runtime_state_db: str | Path,
    capsule_db: str | Path,
    projection: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if projection and str(projection.get("mode") or "").strip().lower() == "projected":
        return sync_sqlite_state_projected(
            source_db=runtime_state_db,
            target_db=capsule_db,
            projection=projection,
        )
    return sync_sqlite_state(source_db=runtime_state_db, target_db=capsule_db)


def export_capsule_to_runtime_state(*, capsule_db: str | Path, runtime_state_db: str | Path) -> dict[str, Any]:
    return sync_sqlite_state(
        source_db=capsule_db,
        target_db=runtime_state_db,
        preserve_newer_target=True,
    )
