from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from getinfo.investigation.evidence_gain import (
    EvidenceClaim,
    EvidenceSet,
    canonical_source_identity,
)
from getinfo.investigation.loop import (
    GovernedStageReceipt,
    InvestigationContract,
    InvestigationLoop,
    InvestigationRoundOutcome,
    InvestigationSynthesisOutcome,
)
from getinfo.runtime.deep_research_acceptance import run_deep_research_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import append_jsonl, utc_now


_INTEGRITY_KEY = b"task10-acceptance-test-integrity-key"


def _acceptance_env(runtime: Path) -> dict[str, str]:
    return {
        "GETINFO_HOME": str(runtime),
        "GETINFO_RUNTIME_PROFILE": "portable_pc",
        "GETINFO_HARNESS_INTEGRITY_KEY": _INTEGRITY_KEY.hex(),
    }


def _source(url: str, evidence_id: str, family: str):
    return canonical_source_identity(
        {
            "url": url,
            "source_type": family,
            "provider": family,
            "evidence_id": evidence_id,
            "raw": {
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "source_family": family,
                    "source_family_verified": True,
                }
            },
        }
    )


def _context_anchor(evidence_ids: tuple[str, ...]) -> str:
    return hashlib.sha256("\0".join(sorted(evidence_ids)).encode("utf-8")).hexdigest()


def _evidence_set(
    *sources,
    claims: tuple[EvidenceClaim, ...] = (),
    gaps: tuple[str, ...] = (),
    label: str,
) -> EvidenceSet:
    evidence_ids = tuple(
        evidence_id for source in sources for evidence_id in source.evidence_ids
    )
    return EvidenceSet(
        sources=tuple(sources),
        claims=claims,
        contradictions=(),
        critical_gaps=gaps,
        blackboard_anchor=f"blackboard_{label}",
        context_anchor=_context_anchor(evidence_ids),
    )


def _stage_receipt(
    receipt_id: str,
    *,
    stage: str,
    evidence_ids: tuple[str, ...],
) -> GovernedStageReceipt:
    return GovernedStageReceipt(
        receipt_id=receipt_id,
        stage=stage,
        status="completed",
        provider="fixture",
        model="fixture-high",
        external_call_ids=(f"call_{receipt_id}",),
        evidence_ids=evidence_ids,
        cost_usd=0.1,
        fallback_used=False,
        error_type=None,
        context_receipt_sha256=_context_anchor(evidence_ids),
    )


class _AcceptanceBackend:
    def __init__(
        self,
        rounds: tuple[InvestigationRoundOutcome, ...],
        synthesis: InvestigationSynthesisOutcome,
    ) -> None:
        self.rounds = list(rounds)
        self.synthesis_outcome = synthesis

    def investigate_round(self, **_: object) -> InvestigationRoundOutcome:
        return self.rounds.pop(0)

    def synthesize(self, **_: object) -> InvestigationSynthesisOutcome:
        return self.synthesis_outcome


def _write_deep_research_run(runtime: Path, run_id: str = "deep_acceptance_run") -> Path:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / run_id
    run_dir.mkdir(parents=True)
    official = _source("https://lab.example.org/world-model", "ev_official", "official_blog")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper_index")
    code = _source("https://github.com/lab/world-model", "ev_code", "code_repository")
    initial = _evidence_set(
        official,
        gaps=("missing_paper_and_code",),
        label="initial",
    )
    after_first = _evidence_set(
        official,
        paper,
        gaps=("missing_code",),
        label="round_1",
    )
    claim = EvidenceClaim(
        claim_id="claim_world_model",
        normalized_proposition="The official method, paper, and implementation describe the same bounded system.",
        claim_type="fact",
        supporting_evidence_ids=("ev_official", "ev_paper", "ev_code"),
        contradicting_evidence_ids=(),
        confidence=0.85,
        unresolved_gaps=(),
    )
    after_second = _evidence_set(
        official,
        paper,
        code,
        claims=(claim,),
        label="round_2",
    )
    first_critic = _stage_receipt(
        "critic_world_model_1",
        stage="critic",
        evidence_ids=after_first.evidence_ids,
    )
    second_critic = _stage_receipt(
        "critic_world_model_2",
        stage="critic",
        evidence_ids=after_second.evidence_ids,
    )
    synthesis_receipt = _stage_receipt(
        "synthesis_world_model",
        stage="synthesis",
        evidence_ids=after_second.evidence_ids,
    )
    backend = _AcceptanceBackend(
        rounds=(
            InvestigationRoundOutcome(
                status="completed",
                evidence=after_first,
                critic_receipt=first_critic,
                next_questions=("Find the independent implementation.",),
                converged=False,
                tool_receipts=(),
                model_receipts=(first_critic,),
                child_task_ids=(),
                cost_usd=0.1,
                wall_seconds=0.1,
            ),
            InvestigationRoundOutcome(
                status="completed",
                evidence=after_second,
                critic_receipt=second_critic,
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(second_critic,),
                child_task_ids=(),
                cost_usd=0.1,
                wall_seconds=0.1,
            ),
        ),
        synthesis=InvestigationSynthesisOutcome(
            status="completed",
            receipt=synthesis_receipt,
            final_claims=(claim,),
            unresolved_gaps=(),
            summary="Grounded synthesis across official, paper, and code evidence.",
            next_questions=(),
            child_task_ids=(),
        ),
    )
    contract = InvestigationContract(
        contract_id="golden_research",
        dossier_id="dossier_world_model",
        objective="Validate a world-model research claim across independent source families.",
        initial_questions=("What independent evidence supports the research claim?",),
        minimum_independent_sources=3,
        minimum_verified_source_families=3,
        max_rounds_budget=2,
    )
    receipt = InvestigationLoop(
        backend=backend,
        state_dir=run_dir / "investigation-state",
        integrity_key=_INTEGRITY_KEY,
    ).run("dossier_world_model", contract, initial_evidence=initial)
    assert receipt.status == "completed_validated"
    typed_receipt = receipt.to_dict()
    typed_rounds = list(typed_receipt["round_receipts"])
    (run_dir / "deep-research-trace.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "run_id": run_id,
                "loop_type": "multi_round_search_critique_synthesis",
                "typed_loop_type": "evidence_gain_investigation",
                "completed": 1,
                "blocked": 0,
                "inspected": 1,
                "round_count": 2,
                "inserted_event_count": 3,
                "generated_task_count": 1,
                "validated_receipt_count": 1,
            "investigation_receipts": [typed_receipt],
                "require_queued": True,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    append_jsonl(
        run_dir / "exploration-loop.jsonl",
        {
            "event": "exploration_round.completed",
            "task_id": "task_world_model",
            "round_index": 0,
            "result_count": 2,
            "critique": {"converged": False, "follow_up_queries": ["world model code lineage"]},
            "investigation_round_receipt": typed_rounds[0],
        },
    )
    append_jsonl(
        run_dir / "exploration-loop.jsonl",
        {
            "event": "exploration_round.completed",
            "task_id": "task_world_model",
            "round_index": 1,
            "result_count": 1,
            "critique": {"converged": True, "follow_up_queries": []},
            "investigation_round_receipt": typed_rounds[1],
        },
    )
    append_jsonl(
        run_dir / "exploration-loop.jsonl",
        {"event": "exploration_loop.completed", "run_id": run_id, "status": "pass"},
    )
    db = run_dir / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_world_model', 'World model research', 'active', 'p0', '{}', ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_world_model', 'topic_world_model', NULL, 'paper_lineage_search', 'completed', 'p0',
                    'public', 'World model research lineage', 'Find papers, code, and next experiments.',
                    '{}', ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES ('raw_synthesis', 'src_deep_research_agent',
                    'getinfo://exploration-synthesis/task_world_model',
                    'World model synthesis', ?, '{}', '{}')
            """,
            (utc_now(),),
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('norm_synthesis', 'raw_synthesis',
                    'getinfo://exploration-synthesis/task_world_model',
                    'fp_world_model_synthesis',
                    ?)
            """,
            (
                json.dumps(
                    {
                        "title": "World model synthesis",
                        "summary": "Synthesis connects papers, code, experiments, and next exploration tasks.",
                        "provider": "deep_research_synthesis",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO exploration_runs
              (id, run_id, task_id, topic_id, status, source_mode, result_raw_event_id,
               result_normalized_event_id, started_at, finished_at, raw_json)
            VALUES ('exploration_run_world_model', ?, 'task_world_model', 'topic_world_model',
                    'completed', 'multi_round_provider_router', 'raw_synthesis',
                    'norm_synthesis', ?, ?, ?)
            """,
            (
                run_id,
                utc_now(),
                utc_now(),
                json.dumps(
                    {
                        "evidence_count": 3,
                        "critiques": [{"converged": False}, {"converged": True}],
                        "investigation_receipt": typed_receipt,
                    }
                ),
            ),
        )
    return run_dir


def test_deep_research_acceptance_writes_production_ready_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime)

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:00:00Z",
        min_rounds=2,
        min_inserted_events=3,
        min_completed_tasks=1,
    )

    assert result["status"] == "pass"
    assert result["runArtifactDir"] == str(run_dir)
    assert result["artifactPath"].endswith("artifacts/deployment/deep-research-acceptance-20260613T060000Z.json")
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks == {
        "deep_research.trace": "pass",
        "deep_research.round_trace": "pass",
        "deep_research.sqlite": "pass",
        "deep_research.synthesis": "pass",
        "deep_research.continuation": "pass",
    }
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    assert persisted["summary"]["roundCount"] == 2
    assert persisted["summary"]["synthesisCount"] == 1


def test_deep_research_acceptance_fails_on_shallow_trace(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="shallow_deep_run")
    trace = json.loads((run_dir / "deep-research-trace.json").read_text(encoding="utf-8"))
    trace["round_count"] = 0
    trace["inserted_event_count"] = 0
    trace["investigation_receipts"][0]["round_receipts"] = []
    (run_dir / "deep-research-trace.json").write_text(json.dumps(trace), encoding="utf-8")

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:01:00Z",
        min_rounds=1,
        min_inserted_events=1,
        min_completed_tasks=1,
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["deep_research.trace"]["status"] == "fail"
    assert "typed round receipt" in checks["deep_research.trace"]["reason"]


def test_deep_research_acceptance_default_requires_multi_round_trace(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="single_round_deep_run")
    trace = json.loads((run_dir / "deep-research-trace.json").read_text(encoding="utf-8"))
    trace["round_count"] = 1
    trace["inserted_event_count"] = 3
    (run_dir / "deep-research-trace.json").write_text(json.dumps(trace), encoding="utf-8")
    rows = [
        json.loads(line)
        for line in (run_dir / "exploration-loop.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows = [row for row in rows if row.get("round_index") != 1]
    (run_dir / "exploration-loop.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:03:00Z",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "pass"
    assert checks["deep_research.trace"]["status"] == "pass"
    assert checks["deep_research.trace"]["validatedReceiptCount"] == 1


def test_deep_research_acceptance_can_target_specific_run_when_newer_shallow_trace_exists(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    good_run = _write_deep_research_run(runtime, run_id="good_deep_run")
    shallow_run = _write_deep_research_run(runtime, run_id="newer_shallow_run")
    trace = json.loads((shallow_run / "deep-research-trace.json").read_text(encoding="utf-8"))
    trace["round_count"] = 0
    trace["inserted_event_count"] = 0
    trace["completed"] = 0
    (shallow_run / "deep-research-trace.json").write_text(json.dumps(trace), encoding="utf-8")

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:02:00Z",
        run_id="good_deep_run",
        min_rounds=2,
        min_inserted_events=3,
        min_completed_tasks=1,
    )

    assert result["status"] == "pass"
    assert result["runArtifactDir"] == str(good_run)


def test_deep_research_acceptance_rejects_high_legacy_counters_without_typed_receipt(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="legacy_counter_only")
    trace_path = run_dir / "deep-research-trace.json"
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    trace.pop("typed_loop_type", None)
    trace.pop("investigation_receipts", None)
    trace["completed"] = 99
    trace["round_count"] = 99
    trace["inserted_event_count"] = 999
    trace_path.write_text(json.dumps(trace), encoding="utf-8")

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:04:00Z",
        run_id="legacy_counter_only",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["deep_research.trace"]["status"] == "fail"
    assert "typed investigation receipt" in checks["deep_research.trace"]["reason"]


def test_deep_research_acceptance_rejects_empty_typed_receipt_object(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="empty_receipt")
    trace_path = run_dir / "deep-research-trace.json"
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    trace["investigation_receipts"] = [{}]
    trace["validated_receipt_count"] = 999
    trace_path.write_text(json.dumps(trace), encoding="utf-8")

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:05:00Z",
        run_id="empty_receipt",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["deep_research.trace"]["status"] == "fail"


def test_deep_research_acceptance_recomputes_counts_and_rejects_tampered_receipt(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="tampered_counts")
    trace_path = run_dir / "deep-research-trace.json"
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    trace["investigation_receipts"][0]["independent_source_count"] = 999
    trace["investigation_receipts"][0]["cumulative_evidence_gain"][
        "new_independent_source_groups"
    ] = ["fabricated"]
    trace_path.write_text(json.dumps(trace), encoding="utf-8")

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:06:00Z",
        run_id="tampered_counts",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["deep_research.trace"]["status"] == "fail"
    assert "HMAC" in checks["deep_research.trace"]["reason"] or "count" in checks[
        "deep_research.trace"
    ]["reason"]


def test_deep_research_acceptance_rejects_sqlite_receipt_without_verified_journal(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="sqlite_fabricated")
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        row = conn.execute("SELECT raw_json FROM exploration_runs LIMIT 1").fetchone()
        raw = json.loads(row[0])
        raw["investigation_receipt"] = {
            "status": "completed_validated",
            "completed_task_count": 1,
            "independent_source_count": 999,
            "round_receipts": [{}],
            "cumulative_evidence_gain": {"scalar": 999},
            "critic_receipt": {"status": "completed"},
            "synthesis_receipt": {"status": "completed"},
            "unresolved_gaps": [],
        }
        conn.execute(
            "UPDATE exploration_runs SET raw_json=?",
            (json.dumps(raw, sort_keys=True),),
        )

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:07:00Z",
        run_id="sqlite_fabricated",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["deep_research.sqlite"]["status"] == "fail"


def test_deep_research_acceptance_allows_integrity_valid_blocked_sibling_run(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="valid_blocked_sibling")
    source = _source("https://lab.example.org/seed", "ev_blocked", "official_blog")
    evidence = _evidence_set(
        source,
        gaps=("missing_independent_sources",),
        label="blocked_sibling",
    )
    blocked_stage = GovernedStageReceipt(
        receipt_id="critic_unavailable",
        stage="critic",
        status="blocked",
        provider="fixture",
        model="fixture-high",
        external_call_ids=("call_unavailable",),
        evidence_ids=evidence.evidence_ids,
        cost_usd=0.0,
        fallback_used=False,
        error_type="http_503",
        context_receipt_sha256=evidence.context_anchor,
    )
    backend = _AcceptanceBackend(
        rounds=(
            InvestigationRoundOutcome(
                status="blocked_model_unavailable",
                evidence=evidence,
                critic_receipt=blocked_stage,
                next_questions=(),
                converged=False,
                tool_receipts=(),
                model_receipts=(blocked_stage,),
                child_task_ids=(),
                cost_usd=0.0,
                wall_seconds=0.1,
            ),
        ),
        synthesis=InvestigationSynthesisOutcome(
            status="blocked_model_unavailable",
            receipt=blocked_stage,
            final_claims=(),
            unresolved_gaps=("missing_independent_sources",),
            summary="",
            next_questions=(),
            child_task_ids=(),
        ),
    )
    blocked_receipt = InvestigationLoop(
        backend=backend,
        state_dir=run_dir / "blocked-investigation-state",
        integrity_key=_INTEGRITY_KEY,
    ).run(
        "dossier_blocked",
        InvestigationContract(
            contract_id="blocked_research",
            dossier_id="dossier_blocked",
            objective="Record a truthful unavailable-provider outcome.",
            initial_questions=("Find independent evidence.",),
            minimum_independent_sources=3,
            minimum_verified_source_families=3,
            max_rounds_budget=1,
        ),
        initial_evidence=evidence,
    )
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_blocked_sibling', 'topic_world_model', NULL, 'paper_lineage_search',
                    'blocked', 'p1', 'public', 'blocked sibling', 'truthful failure', '{}', ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        conn.execute(
            """
            INSERT INTO exploration_runs
              (id, run_id, task_id, topic_id, status, source_mode, result_raw_event_id,
               result_normalized_event_id, started_at, finished_at, raw_json)
            VALUES ('exploration_run_blocked_sibling', 'valid_blocked_sibling',
                    'task_blocked_sibling', 'topic_world_model', 'blocked',
                    'multi_round_provider_router', NULL, NULL, ?, ?, ?)
            """,
            (
                utc_now(),
                utc_now(),
                json.dumps({"investigation_receipt": blocked_receipt.to_dict()}),
            ),
        )

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:07:30Z",
        run_id="valid_blocked_sibling",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "pass"
    assert checks["deep_research.sqlite"]["status"] == "pass"


def test_deep_research_acceptance_rejects_tampered_receipt_journal(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_deep_research_run(runtime, run_id="tampered_journal")
    trace = json.loads((run_dir / "deep-research-trace.json").read_text(encoding="utf-8"))
    journal = Path(trace["investigation_receipts"][0]["journal_path"])
    rows = journal.read_text(encoding="utf-8").splitlines()
    event = json.loads(rows[-1])
    event["payload"]["completed_task_count"] = 0
    rows[-1] = json.dumps(event, sort_keys=True)
    journal.write_text("\n".join(rows) + "\n", encoding="utf-8")

    result = run_deep_research_acceptance(
        repo_root=repo,
        env=_acceptance_env(runtime),
        timestamp="2026-06-13T06:08:00Z",
        run_id="tampered_journal",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert "HMAC" in checks["deep_research.trace"]["reason"]
