from __future__ import annotations

import json
import os
import sqlite3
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


def _copy_table(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    table: str,
    *,
    where_sql: str = "",
    params: Sequence[Any] = (),
) -> int:
    src_cols = _table_columns(src, table)
    dst_cols = set(_table_columns(dst, table))
    cols = [col for col in src_cols if col in dst_cols]
    if not cols:
        return 0
    col_sql = ", ".join(_quote_identifier(col) for col in cols)
    placeholders = ", ".join("?" for _ in cols)
    where = f" WHERE {where_sql}" if where_sql else ""
    rows = src.execute(
        f"SELECT {col_sql} FROM {_quote_identifier(table)}{where}",
        tuple(params),
    ).fetchall()
    if not rows:
        return 0
    dst.executemany(
        f"INSERT OR REPLACE INTO {_quote_identifier(table)} ({col_sql}) VALUES ({placeholders})",
        [tuple(row) for row in rows],
    )
    return len(rows)


def _reconcile_rejected_opportunity_derivatives(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
) -> dict[str, int]:
    """Propagate the action-side tombstone of rejected opportunities."""

    rejected_ids = {
        str(row[0])
        for row in source.execute(
            "SELECT id FROM opportunity_events WHERE verification_status='rejected'"
        ).fetchall()
        if row[0]
    }
    if not rejected_ids:
        return {}
    where_sql, params = _in_filter("event_id", rejected_ids)
    deleted: dict[str, int] = {}
    for table in (
        "opportunity_matches",
        "opportunity_preparation_steps",
        "opportunity_reminders",
        "opportunity_trackers",
    ):
        cursor = target.execute(
            f"DELETE FROM {_quote_identifier(table)} WHERE {where_sql}",
            params,
        )
        if cursor.rowcount:
            deleted[table] = int(cursor.rowcount)
    return deleted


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


def _projection_limit(projection: Mapping[str, Any], key: str) -> int:
    value = projection.get(key)
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ValueError(f"runtime-state projection {key} must be a positive integer")
    try:
        limit = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"runtime-state projection {key} must be a positive integer"
        ) from exc
    if limit <= 0:
        raise ValueError(f"runtime-state projection {key} must be a positive integer")
    return limit


def _active_topic_ids(conn: sqlite3.Connection, limit: int) -> set[str]:
    if not limit:
        return set()
    rows = conn.execute(
        """
        SELECT id
        FROM research_topics
        WHERE lower(status) = 'active'
        ORDER BY
          CASE lower(COALESCE(priority, ''))
            WHEN 'p0' THEN 0
            WHEN 'p1' THEN 1
            WHEN 'p2' THEN 2
            ELSE 9
          END,
          updated_at DESC,
          id
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return {str(row[0]) for row in rows if row[0]}


def _queued_exploration_topic_ids(
    conn: sqlite3.Connection,
    limit: int,
) -> set[str]:
    if not limit:
        return set()
    rows = conn.execute(
        """
        SELECT topic_id
        FROM exploration_tasks
        WHERE lower(status) IN ('running', 'queued', 'candidate')
          AND trim(topic_id) <> ''
        GROUP BY topic_id
        ORDER BY
          MIN(
            CASE lower(status)
              WHEN 'running' THEN 0
              WHEN 'queued' THEN 1
              WHEN 'candidate' THEN 2
              ELSE 9
            END
          ),
          MIN(
            CASE lower(COALESCE(priority, ''))
              WHEN 'p0' THEN 0
              WHEN 'p1' THEN 1
              WHEN 'p2' THEN 2
              ELSE 9
            END
          ),
          MAX(updated_at) DESC,
          topic_id
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return {str(row[0]) for row in rows if row[0]}


def _experiment_topic_ids(conn: sqlite3.Connection, limit: int) -> set[str]:
    if not limit:
        return set()
    rows = conn.execute(
        """
        SELECT topic_id
        FROM experiment_blueprints
        WHERE lower(status) IN ('ready', 'queued', 'running', 'candidate')
          AND trim(topic_id) <> ''
        GROUP BY topic_id
        ORDER BY
          MIN(
            CASE lower(status)
              WHEN 'running' THEN 0
              WHEN 'ready' THEN 1
              WHEN 'queued' THEN 2
              WHEN 'candidate' THEN 3
              ELSE 9
            END
          ),
          MAX(updated_at) DESC,
          topic_id
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return {str(row[0]) for row in rows if row[0]}


_CONTEXT_LIMIT_KEYS = {
    "topic_evidence_per_topic",
    "topic_timeline_per_topic",
    "dossier_evidence_per_dossier",
    "entity_edges_total",
    "source_documents_per_event",
    "artifacts_per_raw_event",
    "dossier_snapshots_per_dossier",
    "exploration_tasks_per_topic",
    "exploration_runs_per_topic",
    "analysis_artifacts_per_topic",
}


def _projection_context_limits(projection: Mapping[str, Any]) -> dict[str, int]:
    raw = projection.get("context_limits")
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError("runtime-state projection context_limits must be a mapping")
    unknown = sorted(set(raw) - _CONTEXT_LIMIT_KEYS)
    if unknown:
        raise ValueError(
            "unsupported runtime-state projection context limit(s): "
            + ", ".join(unknown)
        )
    limits: dict[str, int] = {}
    for key, value in raw.items():
        if isinstance(value, bool):
            raise ValueError(f"runtime-state projection context limit {key} must be positive")
        try:
            limit = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"runtime-state projection context limit {key} must be positive"
            ) from exc
        if limit <= 0:
            raise ValueError(
                f"runtime-state projection context limit {key} must be positive"
            )
        limits[str(key)] = limit
    return limits


def _select_ranked_ids_per_group(
    conn: sqlite3.Connection,
    *,
    table: str,
    id_column: str,
    group_column: str,
    where_sql: str,
    params: Sequence[Any],
    order_sql: str,
    limit: int,
) -> set[str]:
    if where_sql == "0" or not limit:
        return set()
    rows = conn.execute(
        f"""
        SELECT {_quote_identifier(id_column)}
        FROM (
          SELECT
            {_quote_identifier(id_column)},
            ROW_NUMBER() OVER (
              PARTITION BY {_quote_identifier(group_column)}
              ORDER BY {order_sql}
            ) AS projected_rank
          FROM {_quote_identifier(table)}
          WHERE {where_sql}
        )
        WHERE projected_rank <= ?
        """,
        (*tuple(params), limit),
    ).fetchall()
    return {str(row[0]) for row in rows if row[0]}


def _select_ranked_ids(
    conn: sqlite3.Connection,
    *,
    table: str,
    id_column: str,
    where_sql: str,
    params: Sequence[Any],
    order_sql: str,
    limit: int,
) -> set[str]:
    if where_sql == "0" or not limit:
        return set()
    rows = conn.execute(
        f"""
        SELECT {_quote_identifier(id_column)}
        FROM {_quote_identifier(table)}
        WHERE {where_sql}
        ORDER BY {order_sql}
        LIMIT ?
        """,
        (*tuple(params), limit),
    ).fetchall()
    return {str(row[0]) for row in rows if row[0]}


def _projected_filters(
    conn: sqlite3.Connection,
    projection: Mapping[str, Any],
) -> tuple[dict[str, tuple[str, tuple[Any, ...]]], dict[str, Any]]:
    """Build a bounded, dependency-aware view of long-lived SQLite state.

    A run capsule is a replay package for one investigation, not a clone of the
    whole production history. The projection keeps selected topic/source/lens
    context and follows the concrete evidence dependencies needed by the
    pipeline. Tables not listed here are deliberately omitted in projected mode.
    """

    requested_topic_ids = _string_ids(projection.get("topic_ids"))
    requested_source_ids = _string_ids(projection.get("source_ids"))
    source_types = _string_ids(projection.get("source_types"))
    source_statuses = _string_ids(projection.get("source_statuses"))
    lens_ids = _string_ids(projection.get("lens_ids"))
    active_topic_limit = _projection_limit(projection, "active_topic_limit")
    queued_topic_limit = _projection_limit(
        projection,
        "queued_exploration_topic_limit",
    )
    experiment_topic_limit = _projection_limit(
        projection,
        "experiment_topic_limit",
    )
    recent_records_per_source = _projection_limit(
        projection,
        "recent_records_per_source",
    )
    context_limits = _projection_context_limits(projection)
    topic_ids = (
        set(requested_topic_ids)
        | _active_topic_ids(conn, active_topic_limit)
        | _queued_exploration_topic_ids(conn, queued_topic_limit)
        | _experiment_topic_ids(conn, experiment_topic_limit)
    )
    source_ids = set(requested_source_ids)
    if source_types:
        source_ids.update(
            _select_ids(
                conn,
                "sources",
                "id",
                *_in_filter("type", source_types),
            )
        )
    if source_statuses:
        source_ids.update(
            _select_ids(
                conn,
                "sources",
                "id",
                *_in_filter("status", source_statuses),
            )
        )
    if not (topic_ids or source_ids or lens_ids):
        raise ValueError(
            "projected runtime-state import requires an explicit or dynamically "
            "resolved topic, source, or lens"
        )
    resolved_topic_ids = set(topic_ids)
    resolved_source_ids = set(source_ids)
    requested_lens_ids = set(lens_ids)
    # Only explicitly selected sources (and the expert-corpus sources selected
    # below) are allowed to contribute their full event history. A source
    # reached indirectly through topic_evidence may be a shared system source
    # such as src_deep_research_agent; fanning out by that source_id would pull
    # unrelated topics into the run capsule.
    full_history_source_ids = set(requested_source_ids)

    filters: dict[str, tuple[str, tuple[Any, ...]]] = {}

    topic_filter = _in_filter("topic_id", topic_ids)
    topic_id_filter = _in_filter("id", topic_ids)
    filters["research_topics"] = topic_id_filter
    topic_evidence_filter = topic_filter
    topic_evidence_limit = context_limits.get("topic_evidence_per_topic", 0)
    if topic_evidence_limit:
        topic_evidence_ids = _select_ranked_ids_per_group(
            conn,
            table="topic_evidence",
            id_column="id",
            group_column="topic_id",
            where_sql=topic_filter[0],
            params=topic_filter[1],
            order_sql="strength DESC, observed_at DESC, id",
            limit=topic_evidence_limit,
        )
        topic_evidence_filter = _in_filter("id", topic_evidence_ids)
    filters["topic_evidence"] = topic_evidence_filter
    topic_timeline_filter = topic_filter
    topic_timeline_limit = context_limits.get("topic_timeline_per_topic", 0)
    if topic_timeline_limit:
        topic_timeline_ids = _select_ranked_ids_per_group(
            conn,
            table="topic_timeline",
            id_column="id",
            group_column="topic_id",
            where_sql=topic_filter[0],
            params=topic_filter[1],
            order_sql="importance DESC, event_date DESC, id",
            limit=topic_timeline_limit,
        )
        topic_timeline_filter = _in_filter("id", topic_timeline_ids)
    filters["topic_timeline"] = topic_timeline_filter

    topic_refs: set[str] = set()
    if topic_ids:
        where, params = topic_evidence_filter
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
    filters["source_dispatch_state"] = source_filter
    filters["source_dispatch_attempts"] = source_filter
    filters["raw_events"] = history_source_filter
    filters["personal_feed_snapshots"] = history_source_filter
    filters["personal_feed_items"] = history_source_filter
    filters["source_universe_sources"] = source_id_filter
    filters["source_universe_channels"] = source_filter
    filters["source_identity_evidence"] = source_filter
    filters["source_quality_assessments"] = source_filter

    raw_ids = _select_ids(conn, "raw_events", "id", *history_source_filter)
    recent_raw_ids: set[str] = set()
    if recent_records_per_source:
        recent_raw_ids = _select_ranked_ids_per_group(
            conn,
            table="raw_events",
            id_column="id",
            group_column="source_id",
            where_sql=source_filter[0],
            params=source_filter[1],
            order_sql="fetched_at DESC, id",
            limit=recent_records_per_source,
        )
        raw_ids.update(recent_raw_ids)

    capture_receipt_ids = _select_ids(
        conn,
        "source_capture_receipts_v2",
        "id",
        *history_source_filter,
    )
    source_record_ids = _select_ids(
        conn,
        "source_document_records_v2",
        "id",
        *history_source_filter,
    )
    if recent_records_per_source:
        capture_receipt_ids.update(
            _select_ranked_ids_per_group(
                conn,
                table="source_capture_receipts_v2",
                id_column="id",
                group_column="source_id",
                where_sql=source_filter[0],
                params=source_filter[1],
                order_sql="captured_at DESC, id",
                limit=recent_records_per_source,
            )
        )
        source_record_ids.update(
            _select_ranked_ids_per_group(
                conn,
                table="source_document_records_v2",
                id_column="id",
                group_column="source_id",
                where_sql=source_filter[0],
                params=source_filter[1],
                order_sql="updated_at DESC, id",
                limit=recent_records_per_source,
            )
        )
    filters["source_capture_receipts_v2"] = _in_filter("id", capture_receipt_ids)
    filters["source_document_records_v2"] = _in_filter("id", source_record_ids)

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

    opportunity_filter = _or_filters(
        _in_filter("normalized_event_id", normalized_ids),
        _in_filter("source_id", source_ids),
    )
    filters["opportunity_events"] = opportunity_filter
    opportunity_event_ids = _select_ids(
        conn,
        "opportunity_events",
        "id",
        *opportunity_filter,
    )
    opportunity_chunk_refs: set[str] = set()
    if opportunity_event_ids:
        where, params = _in_filter("id", opportunity_event_ids)
        for row in conn.execute(
            "SELECT evidence_ids_json FROM opportunity_events WHERE " + where,
            params,
        ).fetchall():
            try:
                opportunity_chunk_refs.update(_string_ids(json.loads(str(row[0] or "[]"))))
            except (TypeError, json.JSONDecodeError):
                continue
    opportunity_chunk_ids = _existing_ids(
        conn,
        "document_chunks",
        opportunity_chunk_refs,
    )
    opportunity_event_filter = _in_filter("event_id", opportunity_event_ids)
    filters["opportunity_matches"] = opportunity_event_filter
    filters["opportunity_preparation_steps"] = opportunity_event_filter
    filters["opportunity_reminders"] = opportunity_event_filter
    filters["opportunity_trackers"] = opportunity_event_filter

    dossier_where = _in_filter("primary_topic_id", topic_ids)
    dossier_ids = _select_ids(conn, "research_dossiers", "id", *dossier_where)
    dossier_filter = _in_filter("dossier_id", dossier_ids)
    filters["research_dossiers"] = dossier_where
    dossier_evidence_filter = dossier_filter
    dossier_evidence_limit = context_limits.get("dossier_evidence_per_dossier", 0)
    if dossier_evidence_limit:
        dossier_evidence_ids = _select_ranked_ids_per_group(
            conn,
            table="dossier_evidence",
            id_column="id",
            group_column="dossier_id",
            where_sql=dossier_filter[0],
            params=dossier_filter[1],
            order_sql="confidence DESC, added_at DESC, id",
            limit=dossier_evidence_limit,
        )
        dossier_evidence_filter = _in_filter("id", dossier_evidence_ids)
    filters["dossier_evidence"] = dossier_evidence_filter
    for table in (
        "dossier_questions",
        "dossier_claims",
        "dossier_hypotheses",
        "dossier_forecasts",
        "dossier_actions",
        "dossier_events",
    ):
        filters[table] = dossier_filter
    dossier_snapshot_limit = context_limits.get("dossier_snapshots_per_dossier", 0)
    if dossier_snapshot_limit:
        dossier_snapshot_ids = _select_ranked_ids_per_group(
            conn,
            table="dossier_snapshots",
            id_column="id",
            group_column="dossier_id",
            where_sql=dossier_filter[0],
            params=dossier_filter[1],
            order_sql="dossier_version DESC, created_at DESC, id",
            limit=dossier_snapshot_limit,
        )
        filters["dossier_snapshots"] = _in_filter("id", dossier_snapshot_ids)
    else:
        filters["dossier_snapshots"] = dossier_filter

    dossier_document_ids = _select_ids(
        conn,
        "dossier_evidence",
        "source_document_id",
        *dossier_evidence_filter,
    )
    dossier_chunk_ids = _select_ids(
        conn,
        "dossier_evidence",
        "document_chunk_id",
        *dossier_evidence_filter,
    )
    opportunity_document_ids = _select_ids(
        conn,
        "document_chunks",
        "document_id",
        *_in_filter("id", opportunity_chunk_ids),
    )
    document_ref_ids = _existing_ids(conn, "source_documents", topic_refs)
    source_documents_per_event = context_limits.get("source_documents_per_event", 0)
    if source_documents_per_event:
        normalized_document_filter = _in_filter("normalized_event_id", normalized_ids)
        raw_document_filter = _in_filter("raw_event_id", raw_ids)
        document_from_events = _select_ranked_ids_per_group(
            conn,
            table="source_documents",
            id_column="id",
            group_column="normalized_event_id",
            where_sql=normalized_document_filter[0],
            params=normalized_document_filter[1],
            order_sql="updated_at DESC, id",
            limit=source_documents_per_event,
        )
        document_from_events.update(
            _select_ranked_ids_per_group(
                conn,
                table="source_documents",
                id_column="id",
                group_column="raw_event_id",
                where_sql=raw_document_filter[0],
                params=raw_document_filter[1],
                order_sql="updated_at DESC, id",
                limit=source_documents_per_event,
            )
        )
    else:
        document_from_events = _select_ids(
            conn,
            "source_documents",
            "id",
            *_or_filters(
                _in_filter("normalized_event_id", normalized_ids),
                _in_filter("raw_event_id", raw_ids),
            ),
        )
    document_ids = (
        dossier_document_ids
        | document_ref_ids
        | document_from_events
        | opportunity_document_ids
    )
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

    chunk_ids = (
        _select_ids(conn, "document_chunks", "id", *document_filter)
        | dossier_chunk_ids
        | opportunity_chunk_ids
    )
    block_ids = _select_ids(conn, "document_blocks", "id", *document_filter)
    evidence_span_ids = _select_ids(conn, "evidence_spans", "id", *document_filter)
    artifact_ids = _select_ids(
        conn,
        "source_documents",
        "original_artifact_id",
        *document_id_filter,
    )
    raw_artifact_filter = _in_filter("raw_event_id", raw_ids)
    artifacts_per_raw_event = context_limits.get("artifacts_per_raw_event", 0)
    if artifacts_per_raw_event:
        artifact_ids.update(
            _select_ranked_ids_per_group(
                conn,
                table="artifacts",
                id_column="id",
                group_column="raw_event_id",
                where_sql=raw_artifact_filter[0],
                params=raw_artifact_filter[1],
                order_sql="created_at DESC, id",
                limit=artifacts_per_raw_event,
            )
        )
        artifact_filter = _in_filter("id", artifact_ids)
    else:
        artifact_filter = _or_filters(
            _in_filter("id", artifact_ids),
            raw_artifact_filter,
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
    entity_edge_filter = _or_filters(
        _in_filter("from_entity_id", entity_ids),
        _in_filter("to_entity_id", entity_ids),
    )
    entity_edge_limit = context_limits.get("entity_edges_total", 0)
    if entity_edge_limit:
        entity_edge_ids = _select_ranked_ids(
            conn,
            table="entity_edges",
            id_column="id",
            where_sql=entity_edge_filter[0],
            params=entity_edge_filter[1],
            order_sql="confidence DESC, last_seen_at DESC, id",
            limit=entity_edge_limit,
        )
        entity_edge_filter = _in_filter("id", entity_edge_ids)
    filters["entity_edges"] = entity_edge_filter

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
        "forecast_items",
        "hypothesis_portfolio_items",
        "research_action_items",
    ):
        filters[table] = topic_filter
    filters["method_patterns"] = _or_filters(topic_filter, ("topic_id IS NULL", ()))
    idea_ids = _select_ids(conn, "research_ideas", "id", *topic_filter)
    filters["idea_edges"] = _in_filter("from_idea_id", idea_ids)

    exploration_task_limit = context_limits.get("exploration_tasks_per_topic", 0)
    if exploration_task_limit:
        task_ids = _select_ranked_ids_per_group(
            conn,
            table="exploration_tasks",
            id_column="id",
            group_column="topic_id",
            where_sql=topic_filter[0],
            params=topic_filter[1],
            order_sql=(
                "CASE lower(status) "
                "WHEN 'running' THEN 0 WHEN 'queued' THEN 1 "
                "WHEN 'candidate' THEN 2 ELSE 9 END, "
                "CASE lower(COALESCE(priority, '')) "
                "WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 "
                "WHEN 'p2' THEN 2 ELSE 9 END, "
                "updated_at DESC, id"
            ),
            limit=exploration_task_limit,
        )
    else:
        task_ids = _select_ids(conn, "exploration_tasks", "id", *topic_filter)
    exploration_run_filter = _or_filters(
        topic_filter,
        _in_filter("task_id", task_ids),
    )
    exploration_run_limit = context_limits.get("exploration_runs_per_topic", 0)
    if exploration_run_limit:
        exploration_run_ids = _select_ranked_ids_per_group(
            conn,
            table="exploration_runs",
            id_column="id",
            group_column="topic_id",
            where_sql=exploration_run_filter[0],
            params=exploration_run_filter[1],
            order_sql="COALESCE(finished_at, started_at) DESC, id",
            limit=exploration_run_limit,
        )
        filters["exploration_runs"] = _in_filter("id", exploration_run_ids)
        task_ids.update(
            _select_ids(
                conn,
                "exploration_runs",
                "task_id",
                *_in_filter("id", exploration_run_ids),
            )
        )
    else:
        filters["exploration_runs"] = exploration_run_filter
    filters["exploration_tasks"] = _in_filter("id", task_ids)
    filters["experiment_runs"] = topic_filter
    experiment_run_ids = _select_ids(conn, "experiment_runs", "id", *topic_filter)
    filters["experiment_artifacts"] = _in_filter("experiment_run_id", experiment_run_ids)
    filters["result_evaluations"] = _in_filter("experiment_run_id", experiment_run_ids)
    filters["experiment_decisions"] = _in_filter("experiment_run_id", experiment_run_ids)

    analysis_artifact_limit = context_limits.get("analysis_artifacts_per_topic", 0)
    analysis_run_ids: set[str] = set()
    if analysis_artifact_limit:
        analysis_artifact_ids = _select_ranked_ids_per_group(
            conn,
            table="analysis_artifacts",
            id_column="id",
            group_column="topic_id",
            where_sql=topic_filter[0],
            params=topic_filter[1],
            order_sql="updated_at DESC, created_at DESC, id",
            limit=analysis_artifact_limit,
        )
        analysis_artifact_filter = _in_filter("id", analysis_artifact_ids)
        filters["analysis_artifacts"] = analysis_artifact_filter
        analysis_run_ids.update(
            _select_ids(
                conn,
                "analysis_artifacts",
                "analysis_run_id",
                *analysis_artifact_filter,
            )
        )
        analysis_run_filter = _in_filter("analysis_run_id", analysis_run_ids)
        filters["analysis_rounds"] = analysis_run_filter
        filters["analysis_findings"] = analysis_run_filter
    else:
        for table in ("analysis_rounds", "analysis_findings", "analysis_artifacts"):
            analysis_run_ids.update(
                _select_ids(conn, table, "analysis_run_id", *topic_filter)
            )
            filters[table] = topic_filter
        analysis_artifact_ids = _select_ids(
            conn,
            "analysis_artifacts",
            "id",
            *topic_filter,
        )
    filters["analysis_runs"] = _in_filter("id", analysis_run_ids)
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
        "source_types": sorted(source_types),
        "source_statuses": sorted(source_statuses),
        "lens_ids": sorted(requested_lens_ids),
        "active_topic_limit": active_topic_limit,
        "queued_exploration_topic_limit": queued_topic_limit,
        "experiment_topic_limit": experiment_topic_limit,
        "recent_records_per_source": recent_records_per_source,
        "context_limits": context_limits,
        "resolved_topic_ids": sorted(resolved_topic_ids),
        "resolved_source_ids": sorted(resolved_source_ids),
        "expanded_source_ids": sorted(source_ids),
        "full_history_source_ids": sorted(full_history_source_ids),
        "dossier_ids": sorted(dossier_ids),
        "derived_counts": {
            "raw_events": len(raw_ids),
            "recent_raw_events": len(recent_raw_ids),
            "normalized_events": len(normalized_ids),
            "documents": len(document_ids),
            "chunks": len(chunk_ids),
            "opportunity_evidence_chunks": len(opportunity_chunk_ids),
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
    # Existing long-lived caches can lag behind a newly deployed runtime. Run
    # the immutable migrations before projection so filter construction never
    # assumes tables that the cache has not materialized yet.
    init_sqlite(source)
    copied: dict[str, int] = {}
    reconciled: dict[str, int] = {}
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
            count = _copy_table(
                src,
                dst,
                table,
                where_sql=where_sql,
                params=params,
            )
            if count:
                copied[table] = count
        reconciled = _reconcile_rejected_opportunity_derivatives(src, dst)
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
        "reconciled": reconciled,
        "skipped_tables": sorted(skipped),
        "projection": normalized_projection,
    }


def sync_sqlite_state(*, source_db: str | Path, target_db: str | Path) -> dict[str, Any]:
    source = Path(source_db).expanduser().resolve()
    target = Path(target_db).expanduser().resolve()
    init_sqlite(target)
    init_sqlite(source)
    copied: dict[str, int] = {}
    reconciled: dict[str, int] = {}
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.row_factory = sqlite3.Row
        target_tables = set(_table_names(dst))
        for table in _table_names(src):
            if table not in target_tables:
                continue
            count = _copy_table(src, dst, table)
            if count:
                copied[table] = count
        reconciled = _reconcile_rejected_opportunity_derivatives(src, dst)
        dst.commit()
    return {
        "status": "pass",
        "source_db": str(source),
        "target_db": str(target),
        "table_count": len(copied),
        "row_count": sum(copied.values()),
        "tables": copied,
        "reconciled": reconciled,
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
    return sync_sqlite_state(source_db=capsule_db, target_db=runtime_state_db)
