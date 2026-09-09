from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

import getinfo.foresight.candidate_promotion as candidate_promotion_module
from getinfo.dossiers.models import DossierHypothesis
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.dossiers.topic_sync import sync_topic_to_dossier
from getinfo.foresight.candidate_promotion import ForesightCandidatePromoter
from getinfo.foresight.invocation_gateway import ForesightInvocationGateway
from getinfo.foresight.orchestration_service import ProductionForesightOrchestrator
from getinfo.harness.capabilities import (
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.formal_review_executor import FormalReviewModelGateway
from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.integrations.zotero import export_dossier_papers_to_zotero
from getinfo.storage.migration_runner import apply_migrations
from getinfo.studyos.draft_queue import export_dossiers_to_studyos


UTC = dt.UTC
NOW = dt.datetime(2026, 7, 29, 8, 0, tzinfo=UTC)
KEY = b"foresight-candidate-promotion-test-integrity-key"


def test_production_entrypoint_resolves_foresight_critic_gateway() -> None:
    assert (
        candidate_promotion_module.ForesightInvocationGateway
        is ForesightInvocationGateway
    )


class PromotionDriver:
    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider="test_provider",
            model="test-high",
            reasoning_tier="high",
            structured_output=True,
            context_tokens=100_000,
        )

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            provider="test_provider",
            model="test-high",
            status="available",
            checked_at=NOW.isoformat(),
        )

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return CostEstimate(
            provider="test_provider",
            model="test-high",
            estimated_input_tokens=100,
            estimated_output_tokens=100,
            estimated_cost_usd=0.0,
            confidence="exact",
            basis="test",
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if request.agent_id == "foresight_plan_author":
            output = {
                "candidate_sha256": request.metadata["candidate_sha256"],
                "shared_bottleneck": "intervention evaluation",
                "direction": "adopt comparable intervention metrics",
                "alternatives": [
                    "A shared benchmark synchronized otherwise independent releases."
                ],
                "forecast_horizon_days": 45,
                "opportunity": {
                    "opportunity_type": "research",
                    "why_now": (
                        "Three independently owned public research programs exposed "
                        "the same measurable evaluation gap."
                    ),
                    "enabling_changes": [
                        "Three independently maintained public implementations"
                    ],
                    "prerequisites": ["Reproduce one intervention metric"],
                    "competition": 0.2,
                    "expected_value": 0.8,
                    "cost": 0.1,
                    "reversibility": 0.9,
                    "user_fit": 0.8,
                    "uncertainty": 0.25,
                    "novelty": 0.8,
                    "enabling_change_strength": 0.8,
                    "expected_information_gain": 0.85,
                    "tractability": 0.9,
                    "public_confidence": 0.75,
                    "causal_hypothesis": {
                        "catalyst": (
                            "Independent labs released comparable intervention metrics."
                        ),
                        "mechanism": (
                            "Comparable metrics reduce the cost of cross-lab evaluation."
                        ),
                        "alternative_explanations": [
                            "A benchmark temporarily synchronized release timing."
                        ],
                        "counterfactual": (
                            "Without comparable metrics, cross-lab adoption stays flat."
                        ),
                        "observable_discriminators": [
                            "A fourth independent project adopts the metric."
                        ],
                        "reversal_evidence": [
                            "Existing projects remove the metric after evaluation."
                        ],
                    },
                },
                "forecast": {
                    "domain": "ai_research",
                    "reference_class": (
                        "new evaluation metrics adopted by independent labs"
                    ),
                    "base_rate": 0.4,
                    "evidence_quality": 0.85,
                    "resolution_rule": (
                        "Confirm only when an independently maintained public "
                        "repository publishes a measured implementation."
                    ),
                },
                "action": {
                    "action_type": "research",
                    "objective": (
                        "Find and archive the fourth independent implementation."
                    ),
                    "max_minutes": 60,
                    "max_external_calls": 4,
                    "success_criteria": [
                        "Archive one new independent measured implementation."
                    ],
                    "failure_criteria": [
                        "Four bounded queries yield no independent implementation."
                    ],
                    "details": {
                        "missing_evidence": ["fourth independent implementation"],
                        "query_plan": ["Search official repositories and papers."],
                        "stop_condition": (
                            "Stop at one new group or four bounded queries."
                        ),
                    },
                    "priority": "p0",
                },
                # These are deliberately hostile. The deterministic bridge must
                # ignore model-authored identity bindings.
                "evidence_ids": ["rogue_evidence"],
                "source_ids": ["rogue_source"],
            }
        else:
            output = {
                "candidate_sha256": request.metadata["candidate_sha256"],
                "critic_status": "pass",
                "critic_findings": [],
            }
        return ModelResponse(
            status="completed",
            provider="test_provider",
            model="test-high",
            output=output,
            trace_id=f"trace_{len(self.requests)}",
        )

    def record_health(self, response: ModelResponse) -> None:
        return None


def _seed_source(
    connection: sqlite3.Connection,
    suffix: str,
    *,
    privacy_scope: str = "public",
    observed_at: dt.datetime,
) -> None:
    source_id = f"source_{suffix}"
    document_id = f"doc_{suffix}"
    now = NOW.isoformat()
    source_raw = {
        "foresight_identity": {
            "actor_id": f"lab_{suffix}",
            "actor_kind": "lab",
            "owner_id": f"owner_{suffix}",
            "independence_group": f"origin_{suffix}",
            "canonical_work_id": f"work_{suffix}",
            "provenance_kind": {
                "a": "official_release",
                "b": "primary_research",
                "c": "code_release",
            }[suffix],
        }
    }
    connection.execute(
        """
        INSERT INTO source_universe_sources
          (id, identity_key, display_name, source_type, canonical_url,
           lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
           quality_json, admission_json, refresh_policy_json, created_at,
           updated_at, raw_json)
        VALUES (?, ?, ?, 'official_research_blog', ?, 'active', 'fact',
                ?, ?, '{}', '{}', '{}', ?, ?, ?)
        """,
        (
            source_id,
            f"identity_{suffix}",
            f"Lab {suffix.upper()}",
            f"https://lab-{suffix}.example/research",
            f"lab_{suffix}",
            privacy_scope,
            now,
            now,
            json.dumps(source_raw, sort_keys=True),
        ),
    )
    connection.execute(
        """
        INSERT INTO source_identity_evidence
          (id, source_id, evidence_type, source_url, claim_text, confidence,
           verified, independent, observed_at, raw_json)
        VALUES (?, ?, 'canonical_owner_page', ?, ?, 0.99, 1, 1, ?, '{}')
        """,
        (
            f"identity_evidence_{suffix}",
            source_id,
            f"https://lab-{suffix}.example/research",
            f"Canonical identity for lab {suffix}.",
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, NULL, NULL, ?, ?, 'official_research_blog', ?,
                'private_review_required', 'test_fixture', NULL, NULL, ?, ?, ?)
        """,
        (
            document_id,
            f"https://lab-{suffix}.example/research/update",
            f"Canonical update {suffix}",
            privacy_scope,
            json.dumps(
                {
                    "source_id": source_id,
                    "observed_at": observed_at.isoformat(),
                },
                sort_keys=True,
            ),
            observed_at.isoformat(),
            now,
        ),
    )
    text = f"Independent research evidence from lab {suffix}. " * 12
    connection.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
        """,
        (
            f"chunk_{suffix}",
            document_id,
            text,
            len(text),
            f"content_{suffix}",
            observed_at.isoformat(),
        ),
    )


def _seed_candidate_runtime(
    connection: sqlite3.Connection,
    *,
    source_count: int = 3,
    private_suffix: str | None = None,
) -> tuple[SQLiteDossierRepository, str, str]:
    repository = SQLiteDossierRepository(connection)
    service = DossierService(repository)
    dossier = service.create(
        slug="frontier-evaluation",
        title="Frontier evaluation",
        thesis="Independent labs are converging on intervention evaluation.",
        privacy_scope="private",
    )
    suffixes = ("a", "b", "c")[:source_count]
    for index, suffix in enumerate(suffixes):
        privacy_scope = "private_personalized" if suffix == private_suffix else "public"
        observed_at = NOW - dt.timedelta(days=20 - index * 9)
        _seed_source(
            connection,
            suffix,
            privacy_scope=privacy_scope,
            observed_at=observed_at,
        )
        service.attach_evidence(
            dossier.id,
            evidence_id=f"ev_{suffix}",
            evidence_type="source_document",
            ref_type="source_document",
            ref_id=f"doc_{suffix}",
            relation_type="supports",
            claim_type="fact",
            confidence=0.9,
            privacy_scope=privacy_scope,
            source_document_id=f"doc_{suffix}",
            document_chunk_id=f"chunk_{suffix}",
            raw={"observed_at": observed_at.isoformat()},
        )
    evidence_ids = tuple(f"ev_{suffix}" for suffix in suffixes)
    hypothesis_id = "hypothesis_intervention_eval"
    repository.add_hypothesis(
        DossierHypothesis(
            id=hypothesis_id,
            dossier_id=dossier.id,
            question_id=None,
            title="Intervention evaluation becomes a shared bottleneck",
            statement=(
                "Independent releases will make intervention evaluation a "
                "shared model-development bottleneck."
            ),
            status="active",
            confidence=0.7,
            falsification_criteria=(
                "No fourth independent implementation appears by the horizon."
            ),
            evidence_ids=evidence_ids,
            version=1,
            created_at=NOW.isoformat(),
            updated_at=NOW.isoformat(),
        )
    )
    connection.commit()
    service.snapshot(dossier.id)
    candidate_id = "candidate_foresight_frontier"
    payload = {
        "schema": "foresight.forecast_candidate.v1",
        "dossier_id": dossier.id,
        "topic_id": "topic_frontier",
        "source_analysis_artifact_id": "analysis_frontier",
        "hypothesis_id": hypothesis_id,
        "title": "A fourth independent metric implementation",
        "statement": (
            "A fourth independent world-model project will publish a comparable "
            "intervention metric."
        ),
        "horizon": "45 days",
        "probability": 0.7,
        "confirmation_triggers": [
            "A fourth independent repository publishes the metric."
        ],
        "falsifiers": [
            "No fourth independent implementation appears by the horizon."
        ],
        "claim_local_evidence_ids": list(evidence_ids),
        "promotion_path": "governed_foresight_orchestrator",
    }
    connection.execute(
        """
        INSERT INTO candidate_items
          (id, candidate_type, ref_type, ref_id, fingerprint, status, priority,
           evidence_json, evidence_count, first_seen_at, last_seen_at)
        VALUES (?, 'foresight_forecast', 'analysis_artifact', ?, ?, 'candidate',
                'p1', ?, 1, ?, ?)
        """,
        (
            candidate_id,
            "analysis_frontier",
            f"foresight_forecast:{candidate_id}",
            json.dumps(payload, sort_keys=True),
            NOW.isoformat(),
            NOW.isoformat(),
        ),
    )
    connection.commit()
    return repository, dossier.id, candidate_id


def _promoter(
    tmp_path: Path,
    repository: SQLiteDossierRepository,
    driver: PromotionDriver | None,
) -> ForesightCandidatePromoter:
    registry = ModelRegistry((driver,)) if driver is not None else ModelRegistry(())
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    plan_gateway = FormalReviewModelGateway(
        model_registry=registry,
        invocation_journal=journal,
        clock=lambda: NOW,
    )
    critic_gateway = ForesightInvocationGateway(
        model_registry=registry,
        invocation_journal=journal,
        clock=lambda: NOW,
    )
    return ForesightCandidatePromoter(
        repository=repository,
        plan_gateway=plan_gateway,
        orchestrator=ProductionForesightOrchestrator(repository, critic_gateway),
        clock=lambda: NOW,
    )


def test_promotes_candidate_through_governed_plan_and_critic(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(":memory:")
    apply_migrations(connection)
    repository, dossier_id, candidate_id = _seed_candidate_runtime(connection)
    driver = PromotionDriver()

    result = _promoter(tmp_path, repository, driver).promote_pending(connection)

    assert result == {
        "status": "pass",
        "candidate_count": 1,
        "promoted_count": 1,
        "deferred_count": 0,
        "blocked_count": 0,
        "failed_count": 0,
    }
    assert [request.agent_id for request in driver.requests] == [
        "foresight_plan_author",
        "foresight_synthesis",
    ]
    row = connection.execute(
        "SELECT status, evidence_json FROM candidate_items WHERE id=?",
        (candidate_id,),
    ).fetchone()
    assert row is not None and row[0] == "accepted"
    attempt = json.loads(row[1])["_foresight_promotion"]
    assert attempt["status"] == "completed_validated"
    assert set(attempt["evidence_ids"]) == {"ev_a", "ev_b", "ev_c"}
    assert "rogue_evidence" not in attempt["evidence_ids"]
    forecast = repository.list_forecasts(dossier_id)
    action = repository.list_actions(dossier_id)
    assert len(forecast) == 1
    assert len(action) == 1
    assert set(forecast[0].evidence_ids) == {"ev_a", "ev_b", "ev_c"}
    assert action[0].status == "queued"


def test_missing_model_blocks_without_creating_forecast(tmp_path: Path) -> None:
    connection = sqlite3.connect(":memory:")
    apply_migrations(connection)
    repository, dossier_id, candidate_id = _seed_candidate_runtime(connection)

    result = _promoter(tmp_path, repository, None).promote_pending(connection)

    assert result["promoted_count"] == 0
    assert result["blocked_count"] == 1
    assert repository.list_forecasts(dossier_id) == []
    row = connection.execute(
        "SELECT status, evidence_json FROM candidate_items WHERE id=?",
        (candidate_id,),
    ).fetchone()
    assert row is not None and row[0] == "candidate"
    assert json.loads(row[1])["_foresight_promotion"]["status"] == (
        "blocked_model_unavailable"
    )


def test_insufficient_independent_sources_defers_without_model_call(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(":memory:")
    apply_migrations(connection)
    repository, dossier_id, candidate_id = _seed_candidate_runtime(
        connection,
        source_count=2,
    )
    driver = PromotionDriver()

    result = _promoter(tmp_path, repository, driver).promote_pending(connection)

    assert result["deferred_count"] == 1
    assert driver.requests == []
    assert repository.list_forecasts(dossier_id) == []
    row = connection.execute(
        "SELECT status, evidence_json FROM candidate_items WHERE id=?",
        (candidate_id,),
    ).fetchone()
    assert row is not None and row[0] == "candidate"
    assert json.loads(row[1])["_foresight_promotion"]["blockers"] == [
        "minimum_three_independent_public_sources_required"
    ]


def test_private_evidence_cannot_complete_public_convergence(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(":memory:")
    apply_migrations(connection)
    repository, dossier_id, _candidate_id = _seed_candidate_runtime(
        connection,
        private_suffix="c",
    )
    driver = PromotionDriver()

    result = _promoter(tmp_path, repository, driver).promote_pending(connection)

    assert result["deferred_count"] == 1
    assert driver.requests == []
    assert repository.list_forecasts(dossier_id) == []


def test_live_topic_analysis_syncs_and_promotes_through_governed_foresight(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    apply_migrations(connection)
    topic_id = "topic_live_frontier"
    run_id = "run_live_frontier"
    connection.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, 'Live frontier evaluation', 'active', 'p0', ?, ?, ?)
        """,
        (
            topic_id,
            json.dumps(
                {
                    "thesis": (
                        "Independent labs are converging on comparable "
                        "intervention evaluation."
                    )
                }
            ),
            NOW.isoformat(),
            NOW.isoformat(),
        ),
    )
    source_event_ids: list[str] = []
    for index, suffix in enumerate(("a", "b", "c")):
        observed_at = NOW - dt.timedelta(days=20 - index * 9)
        _seed_source(
            connection,
            suffix,
            observed_at=observed_at,
        )
        event_id = f"event_{suffix}"
        source_event_ids.append(event_id)
        connection.execute(
            "UPDATE source_documents SET normalized_event_id=? WHERE id=?",
            (event_id, f"doc_{suffix}"),
        )
        connection.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
               strength, layer, privacy_level, observed_at, raw_json)
            VALUES (?, ?, 'normalized_event', ?, ?, ?, 90, 'fact', 'public', ?, '{}')
            """,
            (
                f"topic_evidence_{suffix}",
                topic_id,
                event_id,
                f"source_{suffix}",
                f"https://lab-{suffix}.example/research/update",
                observed_at.isoformat(),
            ),
        )
    connection.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES ('analysis_live_frontier', ?, 'daily-heavy', 'completed', ?,
                ?, ?, '{}')
        """,
        (
            run_id,
            json.dumps([topic_id]),
            NOW.isoformat(),
            NOW.isoformat(),
        ),
    )
    analysis_artifact = {
        "artifact_type": "analysis_artifact",
        "topic_id": topic_id,
        "source_evidence_ids": source_event_ids,
        "question_tree": [
            {
                "id": "mechanism",
                "question": "What mechanism explains cross-lab convergence?",
                "answer_seed": (
                    "Comparable intervention metrics reduce cross-lab "
                    "evaluation cost."
                ),
                "evidence_ids": source_event_ids,
            }
        ],
        "invention_hypotheses": [
            {
                "title": "Shared intervention evaluation bottleneck",
                "claim": (
                    "Independent releases will make intervention evaluation "
                    "a shared model-development bottleneck."
                ),
                "falsification": (
                    "No fourth independent implementation appears by the horizon."
                ),
                "confidence": 0.7,
                "evidence_ids": source_event_ids,
            }
        ],
        "forecasts": [
            {
                "forecast_text": (
                    "A fourth independent project will publish a comparable "
                    "intervention metric."
                ),
                "horizon": "45 days",
                "trigger_conditions": [
                    "A fourth independent repository publishes the metric."
                ],
                "disconfirming_conditions": [
                    "No fourth independent implementation appears by the horizon."
                ],
                "evidence_ids": source_event_ids,
                "uncertainty": "medium",
                "confidence": 0.7,
            }
        ],
    }
    connection.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at,
           updated_at)
        VALUES ('artifact_live_frontier', 'analysis_live_frontier', ?, ?,
                'accepted', ?, ?, ?, NULL, ?, ?)
        """,
        (
            run_id,
            topic_id,
            json.dumps(analysis_artifact, sort_keys=True),
            json.dumps({"status": "pass", "blockers": []}),
            json.dumps(source_event_ids),
            NOW.isoformat(),
            NOW.isoformat(),
        ),
    )
    connection.execute(
        """
        INSERT INTO publications
          (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
           doi, arxiv_id, raw_json)
        VALUES
          ('paper_frontier_eval', NULL,
           'Comparable Intervention Metrics for World Models',
           'https://arxiv.org/abs/2607.00420',
           'https://arxiv.org/pdf/2607.00420', 'arXiv', '2026-07-20',
           '10.48550/arXiv.2607.00420', '2607.00420', ?)
        """,
        (
            json.dumps(
                {
                    "authors": ["Frontier Evaluator"],
                    "citekey": "evaluatorComparableIntervention2026",
                }
            ),
        ),
    )
    connection.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES
          ('doc_frontier_eval', NULL, NULL,
           'https://arxiv.org/abs/2607.00420',
           'Comparable Intervention Metrics for World Models', 'paper',
           'public', 'public', 'test_fixture', NULL, NULL, ?, ?, ?)
        """,
        (
            json.dumps(
                {
                    "publication_id": "paper_frontier_eval",
                    "source_id": "source_a",
                },
                sort_keys=True,
            ),
            NOW.isoformat(),
            NOW.isoformat(),
        ),
    )
    paper_text = (
        "Comparable intervention metrics expose whether model changes transfer "
        "across independently maintained world-model implementations. " * 8
    )
    connection.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES
          ('chunk_frontier_eval', 'doc_frontier_eval', 0, '[]', ?, ?,
           'content_frontier_eval', '{}', ?)
        """,
        (paper_text, len(paper_text), NOW.isoformat()),
    )
    connection.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
           strength, layer, privacy_level, observed_at, raw_json)
        VALUES
          ('topic_evidence_frontier_eval', ?, 'paper',
           'paper_frontier_eval', 'source_a',
           'https://arxiv.org/abs/2607.00420', 95, 'fact', 'public', ?, '{}')
        """,
        (topic_id, NOW.isoformat()),
    )
    connection.commit()

    sync_result = sync_topic_to_dossier(
        connection,
        topic_id=topic_id,
        run_id=run_id,
    )
    repository = SQLiteDossierRepository(connection)
    driver = PromotionDriver()
    promotion_result = _promoter(tmp_path, repository, driver).promote_pending(
        connection
    )
    dossier_id = str(sync_result["dossier_id"])
    connection.execute(
        """
        INSERT INTO paper_atlases
          (id, dossier_id, focal_paper_id, privacy_scope, created_at)
        VALUES
          ('atlas_frontier_eval', ?, 'paper_frontier_eval', 'private', ?)
        """,
        (dossier_id, NOW.isoformat()),
    )
    connection.execute(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES
          ('experiment_frontier_eval', ?, 'artifact_live_frontier', ?,
           'executed_passed', 'smoke_test',
           'Comparable intervention metric smoke test', '{}', ?, ?, '{}')
        """,
        (
            run_id,
            topic_id,
            NOW.isoformat(),
            (NOW + dt.timedelta(minutes=8)).isoformat(),
        ),
    )
    connection.execute(
        """
        INSERT INTO result_evaluations
          (id, experiment_run_id, status, metric_json, finding, raw_json,
           created_at)
        VALUES
          ('evaluation_frontier_eval', 'experiment_frontier_eval', 'passed',
           '{"baseline":0.42,"candidate":0.67}',
           'Comparable intervention evaluation increased measured transfer.',
           '{}', ?)
        """,
        (NOW.isoformat(),),
    )
    connection.execute(
        """
        INSERT INTO experiment_decisions
          (id, experiment_run_id, topic_id, decision_type, status, metric_json,
           rationale, proposal_uri, raw_json, created_at, updated_at)
        VALUES
          ('decision_frontier_eval', 'experiment_frontier_eval', ?,
           'keep_proposal', 'proposal',
           '{"baseline":0.42,"candidate":0.67}',
           'Keep the metric as a governed research proposal.', NULL, '{}', ?, ?)
        """,
        (topic_id, NOW.isoformat(), NOW.isoformat()),
    )
    connection.commit()
    studyos_result = export_dossiers_to_studyos(
        connection,
        run_id=run_id,
        artifact_dir=tmp_path / "delivery-artifacts",
        dossier_ids=(dossier_id,),
        draft_root=tmp_path / "StudyOS" / "_Inbox" / "GetInformation",
    )
    zotero_result = export_dossier_papers_to_zotero(
        connection,
        run_id=run_id,
        artifact_dir=tmp_path / "delivery-artifacts",
        dossier_ids=(dossier_id,),
        import_root=tmp_path / "Zotero_Import",
    )
    delivered_markdown = Path(
        studyos_result["exported"][0]["target_path"]
    ).read_text(encoding="utf-8")

    assert sync_result["topic_document_evidence_count"] == 3
    assert sync_result["projected_question_count"] == 1
    assert sync_result["projected_hypothesis_count"] == 1
    assert sync_result["projected_forecast_candidate_count"] == 1
    assert promotion_result["promoted_count"] == 1
    assert len(repository.list_forecasts(sync_result["dossier_id"])) == 1
    assert len(repository.list_actions(sync_result["dossier_id"])) == 1
    assert [request.agent_id for request in driver.requests] == [
        "foresight_plan_author",
        "foresight_synthesis",
    ]
    assert studyos_result["status"] == "pass"
    assert "## Forecast Ledger" in delivered_markdown
    assert "## Experiment Ledger" in delivered_markdown
    assert "keep_proposal" in delivered_markdown
    assert "https://lab-a.example/research/update" in delivered_markdown
    assert zotero_result["status"] == "pass"
    assert zotero_result["publication_count"] == 1
    assert "evaluatorComparableIntervention2026" in Path(
        zotero_result["bibtex_path"]
    ).read_text(encoding="utf-8")
