from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from getinfo.intelligence.expert_corpus import audit_expert_operator_coverage, load_expert_corpus_from_db
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import load_data, utc_now, write_json


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else json.dumps(part, ensure_ascii=False, sort_keys=True, default=str) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:size]


def _as_list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _people_by_id(path: Path) -> dict[str, dict[str, Any]]:
    data = load_data(path)
    people = data.get("people") if isinstance(data.get("people"), list) else []
    return {str(person.get("id")): person for person in people if isinstance(person, dict) and person.get("id")}


def _sources_by_id(path: Path) -> dict[str, dict[str, Any]]:
    data = load_data(path)
    sources = data.get("sources") if isinstance(data.get("sources"), list) else []
    return {str(source.get("id")): source for source in sources if isinstance(source, dict) and source.get("id")}


def _upsert_person(conn: sqlite3.Connection, *, person: dict[str, Any], now: str) -> None:
    person_id = str(person["id"])
    conn.execute(
        """
        INSERT INTO people (id, display_name, priority, status, trust_score, raw_json)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          display_name=excluded.display_name,
          priority=COALESCE(people.priority, excluded.priority),
          status=CASE WHEN people.status = 'active' THEN people.status ELSE excluded.status END,
          trust_score=COALESCE(people.trust_score, excluded.trust_score),
          raw_json=excluded.raw_json
        """,
        (
            person_id,
            str(person.get("display_name") or person_id),
            str(person.get("priority") or "p1"),
            str(person.get("status") or "probation"),
            int(person.get("trust_score") or 7),
            json.dumps({"source": "expert_corpus_activation", **person}, ensure_ascii=False, sort_keys=True),
        ),
    )
    handles = person.get("handles") if isinstance(person.get("handles"), dict) else {}
    for platform, handle in handles.items():
        if not handle:
            continue
        channel_id = f"channel_{person_id}_{platform}"
        conn.execute(
            """
            INSERT INTO person_channels
              (id, parent_person_id, platform, handle, url, verification_status, raw_json)
            VALUES (?, ?, ?, ?, ?, 'needs_url_check', ?)
            ON CONFLICT(id) DO UPDATE SET
              handle=excluded.handle,
              url=COALESCE(person_channels.url, excluded.url),
              raw_json=excluded.raw_json
            """,
            (
                channel_id,
                person_id,
                str(platform),
                str(handle),
                f"https://x.com/{handle}" if str(platform).lower() == "x" else None,
                json.dumps({"source": "expert_corpus_activation", "updated_at": now}, ensure_ascii=False, sort_keys=True),
            ),
        )


def _upsert_source(conn: sqlite3.Connection, *, source: dict[str, Any], now: str) -> None:
    source_id = str(source["id"])
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name,
          type=excluded.type,
          platform=excluded.platform,
          status=CASE WHEN sources.status = 'active' THEN sources.status ELSE excluded.status END,
          tier=COALESCE(sources.tier, excluded.tier),
          parent_person_id=COALESCE(sources.parent_person_id, excluded.parent_person_id),
          collector=COALESCE(sources.collector, excluded.collector),
          raw_json=excluded.raw_json
        """,
        (
            source_id,
            str(source.get("name") or source_id),
            source.get("type"),
            source.get("platform"),
            str(source.get("status") or "probation"),
            int(source.get("tier") or 2),
            source.get("parent_person_id"),
            source.get("collector") or "expert_corpus_backfill",
            json.dumps({"source": "expert_corpus_activation", **source}, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO source_health (source_id, updated_at)
        VALUES (?, ?)
        ON CONFLICT(source_id) DO NOTHING
        """,
        (source_id, now),
    )
    parent_person_id = source.get("parent_person_id")
    url = source.get("url")
    if parent_person_id and url:
        channel_id = f"channel_{parent_person_id}_{source_id}"
        conn.execute(
            """
            INSERT INTO person_channels
              (id, parent_person_id, platform, handle, url, verification_status, raw_json)
            VALUES (?, ?, ?, ?, ?, 'needs_url_check', ?)
            ON CONFLICT(id) DO UPDATE SET
              platform=excluded.platform,
              handle=COALESCE(person_channels.handle, excluded.handle),
              url=excluded.url,
              raw_json=excluded.raw_json
            """,
            (
                channel_id,
                str(parent_person_id),
                str(source.get("platform") or "web"),
                source.get("handle"),
                str(url),
                json.dumps({"source_id": source_id, "source": "expert_corpus_activation"}, ensure_ascii=False, sort_keys=True),
            ),
        )


def _trust_tier(source: dict[str, Any]) -> str:
    source_type = str(source.get("type") or "").lower()
    source_role = str(source.get("source_role") or "").lower()
    if "official" in source_type or "owned" in source_role or source_type in {"personal_homepage", "personal_blog", "github_profile", "google_scholar"}:
        return "primary"
    if source_type in {"personal_x", "x_official"}:
        return "commentary"
    return "auxiliary"


def _document_type(source: dict[str, Any]) -> str:
    source_type = str(source.get("type") or "").lower()
    if "scholar" in source_type or "paper" in source_type:
        return "scholar_or_paper_index"
    if "github" in source_type:
        return "code_profile"
    if "x" in source_type:
        return "commentary_channel"
    if "blog" in source_type:
        return "blog"
    if "profile" in source_type:
        return "profile"
    return "source_profile"


def _upsert_corpus_document(
    conn: sqlite3.Connection,
    *,
    lens: dict[str, Any],
    source: dict[str, Any],
    now: str,
) -> str:
    lens_id = str(lens["id"])
    source_id = str(source["id"])
    source_person_id = str(lens.get("source_person_id") or source.get("parent_person_id") or "")
    document_type = _document_type(source)
    doc_id = f"expert_doc_{_digest(lens_id, source_id, source.get('url'), document_type)}"
    summary = " ".join(
        part
        for part in [
            str(lens.get("research_school") or ""),
            str(lens.get("lens_summary") or ""),
            " ".join(str(item) for item in _as_list(lens.get("method_priors"))[:5]),
            f"Source role: {source.get('source_role') or source.get('type')}.",
        ]
        if part
    )
    conn.execute(
        """
        INSERT INTO expert_corpus_documents
          (id, lens_id, source_person_id, source_id, source_url, document_type,
           trust_tier, title, abstract_or_summary, text_chunk_ref,
           citation_metadata_json, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          lens_id=excluded.lens_id,
          source_person_id=excluded.source_person_id,
          source_id=excluded.source_id,
          source_url=excluded.source_url,
          document_type=excluded.document_type,
          trust_tier=excluded.trust_tier,
          title=excluded.title,
          abstract_or_summary=excluded.abstract_or_summary,
          citation_metadata_json=excluded.citation_metadata_json,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            doc_id,
            lens_id,
            source_person_id,
            source_id,
            source.get("url"),
            document_type,
            _trust_tier(source),
            str(source.get("name") or source_id),
            summary[:2400],
            json.dumps(
                {
                    "source_id": source_id,
                    "source_url": source.get("url"),
                    "source_type": source.get("type"),
                    "platform": source.get("platform"),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            json.dumps(
                {
                    "generated_by": "expert_corpus.activate",
                    "lens_id": lens_id,
                    "source": source,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            now,
            now,
        ),
    )
    return doc_id


def _upsert_idea_signatures(conn: sqlite3.Connection, *, lens: dict[str, Any], doc_ids: list[str], now: str) -> list[str]:
    lens_id = str(lens["id"])
    source_person_id = str(lens.get("source_person_id") or "")
    created: list[str] = []
    method_priors = [str(item) for item in _as_list(lens.get("method_priors"))] or [str(lens.get("research_school") or lens_id)]
    transfer_patterns = [str(item) for item in _as_list(lens.get("transfer_patterns"))] or [str(lens.get("id"))]
    long_questions = [str(item) for item in _as_list(lens.get("long_horizon_questions"))] or [str(lens.get("lens_summary") or "")]
    focus = [str(item) for item in _as_list(lens.get("required_output_focus"))]
    for index, method in enumerate(method_priors[:4]):
        transfer = transfer_patterns[index % len(transfer_patterns)]
        signature_id = f"expert_signature_{_digest(lens_id, method, transfer)}"
        payload = {
            "lens_id": lens_id,
            "research_school": lens.get("research_school"),
            "method_prior": method,
            "long_horizon_question": long_questions[index % len(long_questions)],
            "required_output_focus": focus,
            "evidence_doc_ids": doc_ids,
        }
        conn.execute(
            """
            INSERT INTO expert_idea_signatures
              (id, lens_id, source_person_id, evidence_ids_json, long_term_problem,
               method_pattern, evaluation_preference, favored_failure_mode, anti_pattern,
               transfer_pattern, signature_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(lens_id, method_pattern, transfer_pattern) DO UPDATE SET
              evidence_ids_json=excluded.evidence_ids_json,
              long_term_problem=excluded.long_term_problem,
              evaluation_preference=excluded.evaluation_preference,
              favored_failure_mode=excluded.favored_failure_mode,
              anti_pattern=excluded.anti_pattern,
              signature_json=excluded.signature_json,
              updated_at=excluded.updated_at
            """,
            (
                signature_id,
                lens_id,
                source_person_id,
                json.dumps(doc_ids, ensure_ascii=False),
                long_questions[index % len(long_questions)],
                method,
                "; ".join(focus[:3]),
                "weak evidence, no ablation, no falsification",
                "hat swapping without corpus retrieval",
                transfer,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        created.append(signature_id)
    return created


def _ensure_topic(conn: sqlite3.Connection, *, now: str) -> str:
    topic_id = "topic_expert_lens_corpus"
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, 'Expert Lens Corpus', 'active', 'p0', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET status='active', priority='p0', updated_at=excluded.updated_at
        """,
        (
            topic_id,
            json.dumps({"generated_by": "expert_corpus.activate"}, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return topic_id


def _upsert_backfill_task(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    lens: dict[str, Any],
    source_records: list[dict[str, Any]],
    doc_ids: list[str],
    run_id: str,
    now: str,
) -> str:
    lens_id = str(lens["id"])
    query = " ".join(
        [
            str(lens.get("public_label") or lens.get("display_name") or lens_id),
            str(lens.get("research_school") or ""),
            "bootstrap registered primary papers code articles operator corpus",
        ]
    )[:500]
    task_id = f"expert_corpus_task_{_digest(lens_id, query)}"
    source_ids = [str(source["id"]) for source in source_records]
    source_urls = [str(source["url"]) for source in source_records if source.get("url")]
    raw_identity = lens.get("openalex_identity")
    identity = dict(raw_identity) if isinstance(raw_identity, dict) else {}
    canonical_name = str(identity.get("canonical_name") or "").strip()
    if not canonical_name:
        public_label = str(lens.get("public_label") or lens.get("display_name") or "").strip()
        canonical_name = public_label.removesuffix(" public work").strip()
    github_handles = sorted(
        {
            str(source.get("url")).rstrip("/").rsplit("/", 1)[-1]
            for source in source_records
            if str(source.get("platform") or "").lower() == "github" and source.get("url")
        }
    )
    payload = {
        "generated_by": "expert_corpus.activate",
        "origin_run_id": run_id,
        "lens_id": lens_id,
        "source_person_id": lens.get("source_person_id"),
        "source_ids": source_ids,
        "source_urls": source_urls,
        "source_records": [
            {
                key: source.get(key)
                for key in (
                    "id",
                    "name",
                    "url",
                    "type",
                    "platform",
                    "source_role",
                    "fact_status",
                    "handle",
                    "parent_person_id",
                    "operator_evidence_roles",
                    "operator_evidence_confidence",
                    "local_capture_path",
                    "local_capture_member",
                    "local_capture_sha256",
                )
                if source.get(key) is not None
            }
            for source in source_records
        ],
        "person_identity": {
            "canonical_name": canonical_name,
            "aliases": list(identity.get("aliases") or []),
            "openalex_author_ids": list(identity.get("openalex_author_ids") or []),
            "orcids": list(identity.get("orcids") or []),
            "github_handles": github_handles,
            "rejected_domains": list(identity.get("rejected_domains") or []),
            "anchor_work_ids": list(identity.get("anchor_work_ids") or []),
            "anchor_titles": list(identity.get("anchor_titles") or []),
            "anchor_coauthors": list(identity.get("anchor_coauthors") or []),
            "topic_terms": list(identity.get("topic_terms") or []),
            "verified_affiliations": [
                dict(item)
                for item in (identity.get("verified_affiliations") or [])
                if isinstance(item, dict)
            ],
        },
        "expert_corpus_document_ids": doc_ids,
        "provider_hints": ["brave_web", "github_repos", "arxiv_api", "openalex"],
        "research_tier": "expert_corpus_bootstrap",
        "minimum_independent_sources": 3,
        "minimum_verified_source_families": 2,
        "allow_noncritical_gaps": True,
        "bootstrap_acceptance": {
            "method_documents_min": 3,
            "method_source_types_min": 2,
            "primary_documents_min": 1,
            "contrasting_documents_min": 1,
        },
        "success_criteria": [
            "hydrate registered item-level primary works before broad discovery",
            "collect at least three method-eligible documents",
            "cover at least two method source types such as paper, code, article, or talk",
            "retain at least one primary document and one explicit contrasting passage",
            "extract an evidence-backed idea signature and operator vocabulary",
        ],
        "non_goals": [
            "Do not impersonate the source person.",
            "Do not treat X/commentary-only evidence as primary fact.",
            "Do not require a complete biography or exhaustive talk and publication history in this bootstrap task.",
        ],
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, 'expert_corpus_backfill', 'queued', ?, 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status ELSE 'queued' END,
          priority=excluded.priority,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            "p0" if int(lens.get("default_priority") or 9) <= 2 else "p1",
            query,
            "Bootstrap enough verified item-level method evidence for the post-backfill operator audit; queue broader biography and publication coverage as follow-up work.",
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def run_expert_corpus_activation(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    expert_profiles_path: str | Path | None = None,
    people_registry_path: str | Path | None = None,
    sources_registry_path: str | Path | None = None,
    lens_ids: list[str] | tuple[str, ...] | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    connection: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    safe_stamp = _stamp(created_at)
    effective_run_id = run_id or f"expert_corpus_activation_{safe_stamp}"
    db_path = runtime_state_db_path(profile)
    if connection is None and db_path is None:
        raise RuntimeError("Runtime state DB is disabled; expert corpus activation needs durable runtime state.")
    if connection is None:
        assert db_path is not None
        db_path.parent.mkdir(parents=True, exist_ok=True)
        init_sqlite(db_path)
        state_authority = "profile_runtime_db"
        runtime_state_db = str(db_path)
        connection_context = sqlite3.connect(db_path)
    else:
        state_authority = "contract_connection"
        database_rows = connection.execute("PRAGMA database_list").fetchall()
        runtime_state_db = next(
            (str(row[2]) for row in database_rows if len(row) >= 3 and str(row[1]) == "main" and row[2]),
            "contract_connection",
        )
        connection_context = nullcontext(connection)

    profile_path = Path(expert_profiles_path) if expert_profiles_path else repo / "config" / "expert-lens-profiles.yaml"
    people_path = Path(people_registry_path) if people_registry_path else repo / "config" / "people-registry.yaml"
    sources_path = Path(sources_registry_path) if sources_registry_path else repo / "config" / "sources-registry.yaml"
    for path_name in ("profile_path", "people_path", "sources_path"):
        path = locals()[path_name]
        if not path.is_absolute():
            locals()[path_name] = repo / path
    profile_path = profile_path if profile_path.is_absolute() else repo / profile_path
    people_path = people_path if people_path.is_absolute() else repo / people_path
    sources_path = sources_path if sources_path.is_absolute() else repo / sources_path

    all_profiles = load_expert_lens_profiles(profile_path)
    requested_lens_ids = tuple(dict.fromkeys(str(item) for item in (lens_ids or ()) if str(item)))
    requested_set = set(requested_lens_ids)
    profiles = [
        profile
        for profile in all_profiles
        if not requested_set or str(profile.get("id") or "") in requested_set
    ]
    found_lens_ids = {str(profile.get("id") or "") for profile in profiles}
    missing_requested_lens_ids = sorted(requested_set - found_lens_ids)
    people = _people_by_id(people_path)
    sources = _sources_by_id(sources_path)
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    run_dir = profile.paths["artifacts"] / created_at[:10] / effective_run_id
    deployment_dir.mkdir(parents=True, exist_ok=True)
    run_dir.mkdir(parents=True, exist_ok=True)

    missing_people: list[str] = []
    missing_sources: list[str] = []
    activated: list[dict[str, Any]] = []
    person_ids: set[str] = set()
    source_ids: set[str] = set()
    corpus_doc_ids: list[str] = []
    signature_ids: list[str] = []
    task_ids: list[str] = []
    operator_coverage: dict[str, Any] = {}
    with connection_context as conn:
        conn.row_factory = sqlite3.Row
        topic_id = _ensure_topic(conn, now=created_at)
        for lens in profiles:
            lens_id = str(lens["id"])
            person_id = str(lens.get("source_person_id") or "")
            if person_id in people:
                _upsert_person(conn, person=people[person_id], now=created_at)
                person_ids.add(person_id)
            else:
                missing_people.append(person_id or f"{lens_id}:missing_source_person_id")
            lens_source_ids = [str(item) for item in _as_list(lens.get("evidence_ids"))]
            lens_doc_ids: list[str] = []
            activated_source_ids: list[str] = []
            activated_sources: list[dict[str, Any]] = []
            for source_id in lens_source_ids:
                source = sources.get(source_id)
                if source is None:
                    missing_sources.append(source_id)
                    continue
                _upsert_source(conn, source=source, now=created_at)
                source_ids.add(source_id)
                activated_source_ids.append(source_id)
                activated_sources.append(source)
                lens_doc_ids.append(_upsert_corpus_document(conn, lens=lens, source=source, now=created_at))
            corpus_doc_ids.extend(lens_doc_ids)
            signature_ids.extend(_upsert_idea_signatures(conn, lens=lens, doc_ids=lens_doc_ids, now=created_at))
            task_ids.append(
                _upsert_backfill_task(
                    conn,
                    topic_id=topic_id,
                    lens=lens,
                    source_records=activated_sources,
                    doc_ids=lens_doc_ids,
                    run_id=effective_run_id,
                    now=created_at,
                )
            )
            activated.append(
                {
                    "lensId": lens_id,
                    "sourcePersonId": person_id,
                    "sourceCount": len(activated_source_ids),
                    "corpusDocumentCount": len(lens_doc_ids),
                    "taskId": task_ids[-1],
                }
            )
        conn.commit()
        runtime_corpus = load_expert_corpus_from_db(conn, fallback_to_seed=False)
        operator_coverage = audit_expert_operator_coverage(
            profiles=profiles,
            expert_corpus_documents=list(runtime_corpus.get("expert_corpus_documents") or []),
            expert_idea_signatures=list(runtime_corpus.get("expert_idea_signatures") or []),
        )

    checks = {
        "runtime_db_available": connection is not None or bool(db_path and db_path.exists()),
        "profiles_loaded": bool(profiles)
        and not missing_requested_lens_ids
        and (bool(requested_lens_ids) or len(profiles) >= 8),
        "people_synced": len(person_ids) >= len(profiles),
        "source_channels_synced": len(source_ids) >= len(profiles) * 2,
        "corpus_documents_seeded": len(corpus_doc_ids) >= len(profiles) * 2,
        "idea_signatures_seeded": len(signature_ids) >= len(profiles),
        "backfill_tasks_queued": len(task_ids) >= len(profiles),
        "missing_registry_entries_absent": not missing_people and not missing_sources,
        "operator_coverage_audited": bool(operator_coverage),
        "operator_coverage_passed": operator_coverage.get("status") == "pass",
    }
    status = "pass" if all(checks.values()) else "fail"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "runId": effective_run_id,
        "profile": profile.name,
        "repo": str(repo),
        "runtimeStateDb": runtime_state_db,
        "stateAuthority": state_authority,
        "runArtifactDir": str(run_dir),
        "configPaths": {
            "expertProfiles": str(profile_path),
            "peopleRegistry": str(people_path),
            "sourcesRegistry": str(sources_path),
        },
        "summary": {
            "profileCount": len(profiles),
            "requestedLensIds": list(requested_lens_ids),
            "missingRequestedLensIds": missing_requested_lens_ids,
            "personCount": len(person_ids),
            "sourceCount": len(source_ids),
            "corpusDocumentCount": len(corpus_doc_ids),
            "ideaSignatureCount": len(signature_ids),
            "operatorCoveragePassCount": operator_coverage.get("summary", {}).get("lensPassCount"),
            "operatorCoverageFailCount": operator_coverage.get("summary", {}).get("lensFailCount"),
            "backfillTaskCount": len(task_ids),
            "missingPeople": sorted(set(missing_people)),
            "missingSources": sorted(set(missing_sources)),
        },
        "checks": checks,
        "activatedLenses": activated,
        "operatorCoverage": operator_coverage,
    }
    write_json(run_dir / "expert-corpus-activation.json", result)
    artifact_path = deployment_dir / f"expert-corpus-activation-{safe_stamp}.json"
    result["artifactPath"] = str(artifact_path)
    write_json(artifact_path, result)
    return result


def run_expert_corpus_audit(
    *,
    repo_root: str | Path,
    connection: sqlite3.Connection,
    lens_ids: list[str] | tuple[str, ...] | None = None,
    artifact_dir: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    expert_profiles_path: str | Path | None = None,
) -> dict[str, Any]:
    """Audit the hydrated corpus stored in the active contract database.

    Activation verifies that registry seeds and tasks exist. This post-backfill
    audit deliberately reloads the durable rows so a contract cannot proceed on
    the strength of profile metadata or an in-memory collector result alone.
    """

    repo = Path(repo_root).expanduser().resolve()
    created_at = timestamp or utc_now()
    requested_lens_ids = tuple(
        dict.fromkeys(str(item) for item in (lens_ids or ()) if str(item).strip())
    )
    requested_set = set(requested_lens_ids)
    profile_path = Path(expert_profiles_path) if expert_profiles_path else repo / "config" / "expert-lens-profiles.yaml"
    if not profile_path.is_absolute():
        profile_path = repo / profile_path
    profiles = [
        profile
        for profile in load_expert_lens_profiles(profile_path)
        if not requested_set or str(profile.get("id") or "") in requested_set
    ]
    found_lens_ids = {str(profile.get("id") or "") for profile in profiles}
    missing_requested_lens_ids = sorted(requested_set - found_lens_ids)

    connection.row_factory = sqlite3.Row
    runtime_corpus = load_expert_corpus_from_db(connection, fallback_to_seed=False)
    audit = audit_expert_operator_coverage(
        profiles=profiles,
        expert_corpus_documents=list(runtime_corpus.get("expert_corpus_documents") or []),
        expert_idea_signatures=list(runtime_corpus.get("expert_idea_signatures") or []),
    )
    production_status = str(audit.get("productionReadinessStatus") or "fail")
    status = "pass" if production_status == "pass" and not missing_requested_lens_ids else "blocked"
    database_rows = connection.execute("PRAGMA database_list").fetchall()
    runtime_state_db = next(
        (str(row[2]) for row in database_rows if len(row) >= 3 and str(row[1]) == "main" and row[2]),
        "contract_connection",
    )
    output_dir = Path(artifact_dir) if artifact_dir is not None else repo / "artifacts" / "expert-corpus-audits"
    output_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = output_dir / "expert-corpus-audit.json"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "runId": run_id,
        "stateAuthority": "contract_connection",
        "runtimeStateDb": runtime_state_db,
        "requestedLensIds": list(requested_lens_ids),
        "missingRequestedLensIds": missing_requested_lens_ids,
        "productionReadinessStatus": production_status,
        "productionNotReadyLensIds": list(audit.get("productionNotReadyLensIds") or []),
        "corpusDocumentCount": int(audit.get("summary", {}).get("documentCount") or 0),
        "ideaSignatureCount": int(audit.get("summary", {}).get("ideaSignatureCount") or 0),
        "operatorCoverage": audit,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
