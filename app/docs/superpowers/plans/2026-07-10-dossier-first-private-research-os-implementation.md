# Dossier-First Private Research OS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild GetInformation around durable Research Dossiers, a model-agnostic research harness, truthful multi-round investigation, executable experiments, a live control console, and first-class StudyOS/GitHub integration.

**Architecture:** Preserve the useful collector, evidence, database, private-source, and runtime assets, but route them through a new dossier state machine. Separate sensing, evidence, investigation, experiment, foresight, output, and evolution responsibilities; use Postgres as production state, object storage for large artifacts, SQLite only for isolated tests and portable run capsules.

**Tech Stack:** Python 3.11+, PostgreSQL 16, SQLite, FastAPI, Pydantic, psycopg 3, React 19, TypeScript, Vite, Vitest, Playwright, systemd, launchd, Obsidian Markdown, Git, and provider adapters for OpenAI-compatible CPA, Gemini/Vertex, and Codex CLI.

## Global Constraints

- Production runs use PostgreSQL; tests always use a temporary SQLite database or an explicitly provisioned temporary PostgreSQL database.
- No import-time environment loading or filesystem mutation is allowed.
- No model, search provider, or parser fallback may be recorded as completed research.
- Every final claim must reference evidence IDs; every forecast must include uncertainty, horizon, triggers, and disconfirming evidence.
- Mac browser profiles and private full-text captures remain local unless explicitly exported as private-scoped capsules.
- Secrets, cookies, browser profiles, database dumps, and private full text never enter GitHub.
- Destructive cleanup requires a reviewed manifest, content hashes, retained recovery bundle, and explicit approval receipt.
- The current Azure VPS is the control plane, not a GPU training host.
- Dashboard styling uses StudyOS fonts, restrained gray/black and light themes, compact layouts, and minimal rounded containers.
- Every implementation task follows TDD and ends with a focused commit after the repository baseline exists.
- The system remains portable across Linux VPS providers and replaceable model vendors.
- The complete research path must remain usable with one strong reasoning and multimodal model;
  additional providers are optional accelerators or reviewers, not correctness dependencies.
- Factual paper graphs render from evidence-backed structured data; generated images are explanatory
  artifacts and never factual evidence.
- Formal reports, Paper Atlas views, and generated explanatory media cannot publish a first draft;
  each must preserve deterministic, semantic, and visual review receipts.
- User review checkpoints are limited to cleanup approval, first Golden Dossier, dashboard visual selection, and release acceptance unless credentials, CAPTCHA, paid compute, or irreversible actions block progress.

---

## Program File Structure

```text
src/getinfo/
  dossiers/
    models.py                 typed dossier domain records
    repository.py             storage-neutral dossier repository interface
    sqlite_repository.py      isolated test/capsule implementation
    postgres_repository.py    production implementation
    state_machine.py          truthful dossier transitions
    service.py                dossier use cases and event recording
    migration.py              legacy topic/analysis migration
  sources/
    models.py                 governed sources, channels, and trust lifecycle
    registry.py               source registry and admission decisions
    identity.py               person/org/channel identity reconciliation
    quality.py                vector quality and capture-health evaluation
    discovery.py              graph expansion and candidate generation
    profiles.py               person/lab/org/specialist profile assembly
    coverage.py               coverage, freshness, and historical-depth audit
    capture_policy.py         access, privacy, and original-storage policy
  source_documents/
    repository.py             versioned original and clean document records
    versioning.py             content hashes, semantic diffs, and anchors
    reader.py                 safe private reader payloads
  harness/
    contracts.py              ResearchContract and output requirements
    capabilities.py           model/tool capability declarations
    drivers.py                ModelDriver protocol and registry
    adapters/
      cpa.py                  OpenAI-compatible CPA adapter
      gemini.py               Gemini/Vertex adapter
      codex_cli.py             Codex CLI adapter
    blackboard.py             shared dossier research state
    context.py                context allocation and receipts
    orchestrator.py           dynamic task graph and escalation
    evaluator.py              deterministic and semantic quality gates
    traces.py                 provider-safe trace records
  investigation/
    planner.py                question-tree and search planning
    loop.py                   search/read/critique/re-search loop
    evidence_gain.py          convergence and novelty calculation
    synthesis.py              grounded dossier synthesis
  paper_atlas/
    models.py                 paper nodes, evidence-backed edges, clusters, and visual specs
    resolver.py               DOI/arXiv/OpenAlex identity and reference reconciliation
    relations.py              citation, coupling, co-citation, semantic, and method relations
    lineage.py                ancestry, descendants, nearest-neighbor, and novelty analysis
    opportunities.py          structural holes, contradictions, and future hypotheses
    visual_spec.py            deterministic graph and comparison specifications
  multimodal/
    models.py                 media capability and review-domain records
    driver.py                 image generation and vision-review capability port
    review_loop.py            bounded draft, critique, revision, and selection state machine
    screenshot_review.py      responsive and exported-artifact visual inspection
    provenance.py             prompt, input, model, candidate, and decision receipts
  foresight/
    trajectories.py           30/90/150-day trajectory analysis
    convergence.py            cross-lab and cross-field convergence
    opportunities.py          weak signals and opportunity vectors
    forecasts.py              forecast ledger and scoring
    actions.py                research/learning/build action compiler
  renderers/
    dossier_markdown.py       portable and Obsidian Markdown
    dossier_html.py           professional HTML research article
    daily_delta.py            dossier delta briefs
    shared.py                 citation and media primitives
  integrations/
    studyos.py                StudyOS intake and promotion manifests
    zotero.py                 paper metadata/citekey adapter
    github.py                 sanitized repository sync manifests
  api/
    app.py                    FastAPI application
    dependencies.py           runtime/repository injection
    routes/
      overview.py
      dossiers.py
      research_runs.py
      graph.py
      paper_atlas.py
      multimodal_review.py
      experiments.py
      foresight.py
      outputs.py
      agents.py
      operations.py
webui/
  src/                        React/TypeScript control console
  tests/                      Vitest component tests
  e2e/                        Playwright visual and workflow tests
```

Existing modules are migrated behind these boundaries before obsolete paths are removed.

---

### Task 1: Establish a Recoverable Git and Artifact Baseline

**Files:**
- Create: `.gitignore`
- Create: `src/getinfo/runtime/recovery_manifest.py`
- Create: `scripts/build_recovery_manifest.py`
- Create: `tests/test_recovery_manifest.py`
- Create: `docs/operations/recovery-baseline.md`

**Interfaces:**
- Produces: `build_recovery_manifest(repo_root: Path, runtime_root: Path) -> dict[str, Any]`
- Produces: `artifacts/recovery/<timestamp>/manifest.json` and `manifest.md`
- Consumed by: Task 2 retention execution and final restore acceptance.

- [ ] **Step 1: Write the failing manifest classification test**

```python
def test_recovery_manifest_classifies_secrets_and_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "src").mkdir(parents=True)
    (repo / "src/app.py").write_text("print('ok')\n")
    (runtime / "evidence").mkdir(parents=True)
    (runtime / "evidence/source.md").write_text("evidence")
    (runtime / "secrets").mkdir()
    (runtime / "secrets/auth.json").write_text("secret")

    result = build_recovery_manifest(repo, runtime)

    by_path = {item["path"]: item for item in result["items"]}
    assert by_path["evidence/source.md"]["retention_class"] == "immutable_evidence"
    assert by_path["secrets/auth.json"]["retention_class"] == "secret_excluded"
    assert len(by_path["evidence/source.md"]["sha256"]) == 64
```

- [ ] **Step 2: Run the test and verify failure**

Run: `python3 -m pytest tests/test_recovery_manifest.py -v`
Expected: FAIL because `getinfo.runtime.recovery_manifest` does not exist.

- [ ] **Step 3: Implement deterministic classification and hashing**

```python
RETENTION_RULES = (
    ("secrets/", "secret_excluded"),
    (".secrets/", "secret_excluded"),
    ("browser-profiles/", "secret_excluded"),
    ("evidence/", "immutable_evidence"),
    ("private-snapshots/", "immutable_evidence"),
    ("reports/", "active_research"),
    ("runs/", "reproducible_run"),
    ("pytest-", "ephemeral"),
)

def build_recovery_manifest(repo_root: Path, runtime_root: Path) -> dict[str, Any]:
    """Return sorted path, size, mtime, hash, and retention records without secrets."""
```

The CLI must default to dry-run, redact excluded paths, and never print file contents.

- [ ] **Step 4: Add `.gitignore` before initializing Git**

```gitignore
.env
.venv/
.secrets/
secrets/
artifacts/
data/
backups/
logs/
node_modules/
webui/node_modules/
webui/dist/
*.sqlite
*.sqlite3
*.db
*.dump
__pycache__/
.pytest_cache/
.DS_Store
```

- [ ] **Step 5: Verify manifest and secret exclusion**

Run: `python3 scripts/build_recovery_manifest.py --repo-root . --runtime-root . --dry-run`
Expected: status `pass`, nonzero item counts, and zero secret-content fields.

- [ ] **Step 6: Initialize the repository and create the baseline commit**

```bash
git init -b main
git add .gitignore AGENTS.md README.md pyproject.toml src scripts tests config contracts docs harness systemd launchd
git diff --cached --check
git commit -m "chore: establish recoverable GetInformation baseline"
```

Expected: clean baseline commit with no artifacts, databases, secrets, browser profiles, or backups.

---

### Task 2: Build Manifest-Driven VPS Retention and Emergency Recovery

**Files:**
- Create: `src/getinfo/runtime/retention.py`
- Create: `src/getinfo/runtime/retention_approval.py`
- Create: `src/getinfo/runtime/remote_retention.py`
- Create: `src/getinfo/runtime/recovery_verifier.py`
- Create: `scripts/retention_plan.py`
- Create: `scripts/retention_execute.py`
- Create: `scripts/create_retention_approval.py`
- Create: `scripts/verify_recovery_bundle.py`
- Create: `tests/test_runtime_retention.py`
- Create: `tests/test_retention_approval.py`
- Create: `tests/test_remote_retention.py`
- Create: `tests/test_recovery_bundle_verification.py`
- Create: `tests/test_retention_cli.py`
- Create: `tests/test_runtime_host_health.py`
- Modify: `systemd/getinfo-backup.service`
- Modify: `systemd/getinfo-health.service`
- Create: `docs/operations/runtime-retention.md`

**Interfaces:**
- Produces: `build_retention_plan(runtime_root: Path, policy: RetentionPolicy) -> RetentionPlan`
- Produces: `execute_retention_plan(plan_path: Path, approval_receipt: Path) -> dict[str, Any]`
- Produces: `create_approval_receipt(plan_path, recovery_proof_path, approved_actions, expiry) -> ApprovalReceipt`.
- Consumes: Task 1 manifest hashes.

- [ ] **Step 1: Write failing retention safety tests**

```python
def test_retention_never_deletes_immutable_or_unapproved_paths(tmp_path: Path) -> None:
    plan = build_retention_plan(
        tmp_path,
        RetentionPolicy(keep_daily_runs_days=7, keep_runtime_bundles=2),
    )
    assert all(item.action != "delete" for item in plan.items if item.retention_class == "immutable_evidence")
    with pytest.raises(MissingApprovalReceipt):
        execute_retention_plan(plan.path, tmp_path / "missing-approval.json")
```

- [ ] **Step 2: Verify failure**

Run: `python3 -m pytest tests/test_runtime_retention.py -v`
Expected: FAIL because retention interfaces do not exist.

- [ ] **Step 3: Implement exact retention policy**

```python
@dataclass(frozen=True)
class RetentionPolicy:
    keep_daily_runs_days: int = 7
    keep_weekly_capsules: int = 8
    keep_runtime_bundles: int = 2
    keep_monthly_bundles: int = 6
    disk_warning_percent: int = 70
    disk_critical_percent: int = 85
```

The planner must classify actions as `keep_online`, `compact`, `archive`, `delete_after_approval`, or `quarantine`; duplicate files require matching SHA-256 before deletion.

- [ ] **Step 4: Generate the live VPS cleanup manifest**

Run locally so the full VPS does not need space for another artifact:

```bash
python3 scripts/retention_plan.py \
  --remote info \
  --runtime-root /opt/getinformation \
  --output artifacts/recovery/vps-retention-plan.json
```

Expected: plan identifies the 87 GB run tree and 31 GB runtime-bundle tree without deleting anything.

- [ ] **Step 5: Prove a recovery point before requesting approval**

```bash
python3 scripts/verify_recovery_bundle.py \
  --bundle /expanded-or-offhost/getinformation-runtime-YYYYMMDD.tar.gz \
  --plan artifacts/recovery/vps-retention-plan.json \
  --restore-target /expanded-or-offhost/restore-proof \
  --output artifacts/recovery/vps-recovery-proof.json
```

The proof must bind the inventory and plan SHA-256, verify the selected bundle's complete gzip/tar
integrity, verify embedded PostgreSQL/SQLite manifests and hashes, and record an off-host or
expanded-volume restore target. A spot check or bundle header is not sufficient. If no safe target
has enough capacity, the cleanup checkpoint remains blocked before service stop.

- [ ] **Step 6: Create an exact, expiring approval receipt at the user checkpoint**

The receipt schema is:

```json
{
  "schemaVersion": 1,
  "approved": true,
  "planSha256": "<64 lowercase hex characters>",
  "manifestSha256": "<64 lowercase hex characters>",
  "recoveryProofSha256": "<64 lowercase hex characters>",
  "approvedActionIds": ["<exact action id>"],
  "approvedBy": "George",
  "approvedAt": "<UTC ISO-8601>",
  "expiresAt": "<UTC ISO-8601 no more than two hours later>"
}
```

`create_retention_approval.py` requires the user-confirmed plan hash and never defaults to all
actions. `retention_execute.py` rejects hash mismatch, expiry, missing recovery proof, added action,
or an approval created before the final plan.

- [ ] **Step 7: Stop writers before approved cleanup**

```bash
ssh info 'sudo systemctl stop getinfo-*.timer getinfo-*.service postgresql@16-main.service'
```

Expected: no run, backup, or database writer remains active. This step occurs only immediately before the reviewed cleanup execution.

- [ ] **Step 8: Execute only the approved manifest and restore services**

Run: `python3 scripts/retention_execute.py --plan artifacts/recovery/retention-plan.json --approval-receipt artifacts/recovery/cleanup-approval.json --remote info --execute`
Expected: disk usage below 70%, retained bundle hashes verified, PostgreSQL starts, and `curl http://127.0.0.1:8765/healthz` returns 200.

- [ ] **Step 9: Commit the retention implementation**

```bash
git add src/getinfo/runtime/retention.py src/getinfo/runtime/retention_approval.py scripts/retention_plan.py scripts/retention_execute.py scripts/create_retention_approval.py scripts/verify_recovery_bundle.py tests/test_runtime_retention.py tests/test_retention_approval.py systemd docs/operations/runtime-retention.md
git commit -m "feat: add manifest-driven runtime retention"
```

---

### Task 3: Isolate Production, Development, Test, and Capsule Runtime State

**Files:**
- Create: `src/getinfo/runtime/context.py`
- Modify: `src/getinfo/runtime/profile.py`
- Modify: `src/getinfo/runtime/env.py`
- Modify: `src/getinfo/pipeline/contract_runner.py`
- Modify: `src/getinfo/intelligence/ai_agents.py`
- Modify: `src/getinfo/runtime/ai_provider_readiness.py`
- Create: `tests/conftest.py`
- Create: `tests/test_runtime_context_isolation.py`
- Modify: `config/runtime-profiles.yaml`
- Modify: `.gitignore`
- Create: `docs/architecture/runtime-context-isolation.md`

**Interfaces:**
- Produces: `RuntimeContext.from_environment(repo_root: Path) -> RuntimeContext`
- Produces explicit `data_root`, `artifact_root`, `report_root`, `database_url`, `capsule_path`, and `environment` fields.
- Consumed by every collector, contract, report, API, and runtime command.

- [ ] **Step 1: Write tests proving tests cannot resolve production paths**

```python
def test_test_context_rejects_production_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GETINFO_ENV", "test")
    monkeypatch.setenv("GETINFO_DATABASE_URL", "postgresql://prod.example/getinfo")
    with pytest.raises(UnsafeRuntimeContext):
        RuntimeContext.from_environment(tmp_path)

def test_contract_uses_injected_runtime_context(tmp_path: Path) -> None:
    context = RuntimeContext.for_test(tmp_path)
    result = run_contract(contract_path, project_root=tmp_path, runtime_context=context, dry_run=True)
    assert Path(result["artifact_dir"]).is_relative_to(tmp_path / "artifacts")
```

- [ ] **Step 2: Verify the tests fail**

Run: `python3 -m pytest tests/test_runtime_context_isolation.py tests/test_contract_runner.py -v`
Expected: failures reproduce the current hard-coded local artifact routing.

- [ ] **Step 3: Implement immutable runtime context and remove import-time `.env` loading**

```python
@dataclass(frozen=True)
class RuntimeContext:
    environment: Literal["production", "development", "test", "capsule"]
    repo_root: Path
    data_root: Path
    artifact_root: Path
    report_root: Path
    database_url: str | None
    capsule_path: Path | None
```

`ai_agents.py` may load an explicitly supplied env file from the application entry point, but must not mutate `os.environ` during module import.

- [ ] **Step 4: Add an autouse isolated test context**

```python
@pytest.fixture(autouse=True)
def isolate_getinfo_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GETINFO_ENV", "test")
    monkeypatch.setenv("GETINFO_HOME", str(tmp_path / "runtime"))
    monkeypatch.setenv("GETINFO_RUNTIME_STATE_DB", str(tmp_path / "runtime/test.sqlite"))
    monkeypatch.delenv("GETINFO_DATABASE_URL", raising=False)
```

- [ ] **Step 5: Run runtime and provider tests**

Run: `python3 -m pytest tests/test_runtime_context_isolation.py tests/test_contract_runner.py tests/test_ai_provider_readiness.py tests/test_ai_provider_activation_watcher.py -v`
Expected: PASS without writing to `data/runtime.sqlite` or repo-level artifacts.

- [ ] **Step 6: Commit**

```bash
git add src/getinfo/runtime/context.py src/getinfo/runtime/profile.py src/getinfo/runtime/env.py src/getinfo/pipeline/contract_runner.py src/getinfo/intelligence/ai_agents.py tests config/runtime-profiles.yaml
git commit -m "fix: isolate runtime state by environment"
```

---

### Task 4: Add Versioned Database Migrations and Dossier Schema

**Files:**
- Create: `src/getinfo/storage/migration_runner.py`
- Create: `src/getinfo/storage/migrations/__init__.py`
- Create: `src/getinfo/storage/migrations/0001_existing_schema.sql`
- Create: `src/getinfo/storage/migrations/0002_research_dossiers.sql`
- Create: `scripts/migrate_database.py`
- Create: `tests/test_dossier_schema.py`
- Modify: `src/getinfo/storage/schema.sql`
- Modify: `src/getinfo/storage/sqlite_capsule.py`
- Modify: `src/getinfo/runtime/db.py`
- Modify: `tests/test_runtime_db.py`

**Interfaces:**
- Produces: `apply_migrations(connection, target_version: int | None = None) -> MigrationResult`
- Produces dossier tables and an append-only `dossier_events` stream.

- [ ] **Step 1: Write the idempotent schema test**

```python
def test_dossier_migration_is_idempotent(sqlite_connection: sqlite3.Connection) -> None:
    first = apply_migrations(sqlite_connection)
    second = apply_migrations(sqlite_connection)
    assert first.current_version == 2
    assert second.applied_versions == []
    tables = table_names(sqlite_connection)
    assert {"research_dossiers", "dossier_evidence", "dossier_questions", "dossier_claims", "dossier_hypotheses", "dossier_forecasts", "dossier_actions", "dossier_events", "dossier_snapshots"} <= tables
```

- [ ] **Step 2: Verify failure**

Run: `python3 -m pytest tests/test_dossier_schema.py -v`
Expected: FAIL because migration runner and tables do not exist.

- [ ] **Step 3: Create the dossier schema**

The migration must define stable text IDs, foreign keys, JSON payload columns compatible with SQLite/Postgres adapters, timestamps, privacy scope, version numbers, and indexes on status, priority, topic, updated time, and evidence IDs.

```sql
CREATE TABLE research_dossiers (
  id TEXT PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  thesis TEXT NOT NULL,
  status TEXT NOT NULL,
  maturity TEXT NOT NULL,
  priority TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE dossier_events (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id),
  sequence_no INTEGER NOT NULL,
  event_type TEXT NOT NULL,
  actor_type TEXT NOT NULL,
  actor_id TEXT,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(dossier_id, sequence_no)
);
```

- [ ] **Step 4: Test SQLite and PostgreSQL migration paths**

Run: `python3 -m pytest tests/test_dossier_schema.py tests/test_schema.py tests/test_runtime_db.py -v`
Expected: PASS for SQLite; PostgreSQL test skips only when `GETINFO_TEST_DATABASE_URL` is absent.

- [ ] **Step 5: Commit**

```bash
git add src/getinfo/storage/migration_runner.py src/getinfo/storage/migrations src/getinfo/storage/schema.sql scripts/migrate_database.py tests/test_dossier_schema.py
git commit -m "feat: add versioned dossier schema"
```

---

### Task 5: Implement the Dossier Domain Model, Repository, and State Machine

**Files:**
- Create: `src/getinfo/dossiers/__init__.py`
- Create: `src/getinfo/dossiers/models.py`
- Create: `src/getinfo/dossiers/repository.py`
- Create: `src/getinfo/dossiers/sqlite_repository.py`
- Create: `src/getinfo/dossiers/postgres_repository.py`
- Create: `src/getinfo/dossiers/state_machine.py`
- Create: `src/getinfo/dossiers/service.py`
- Create: `tests/test_dossier_repository.py`
- Create: `tests/test_dossier_state_machine.py`

**Interfaces:**
- Produces: `DossierRepository` protocol.
- Produces: `DossierService.create`, `attach_evidence`, `record_question`, `record_claim`, `transition`, and `snapshot`.
- Consumed by investigation, experiments, renderers, API, and integrations.

- [ ] **Step 1: Write state transition tests**

```python
@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("candidate", "grounding"),
        ("grounding", "investigating"),
        ("investigating", "researched_with_gaps"),
        ("investigating", "researched_validated"),
        ("researched_validated", "experimenting"),
        ("experimenting", "active_program"),
        ("active_program", "superseded"),
    ],
)
def test_allowed_dossier_transitions(source: str, target: str) -> None:
    assert validate_transition(source, target).allowed

def test_model_fallback_cannot_complete_research() -> None:
    receipt = ResearchReceipt(model_status="fallback", independent_source_count=1)
    decision = validate_completion(receipt)
    assert decision.target_status == "blocked_model_unavailable"
```

- [ ] **Step 2: Write repository parity tests**

Use the same test suite against SQLite and PostgreSQL repository factories. Verify append-only event sequence, optimistic version checks, and snapshot reconstruction.

- [ ] **Step 3: Implement typed records**

```python
class DossierStatus(StrEnum):
    CANDIDATE = "candidate"
    GROUNDING = "grounding"
    INVESTIGATING = "investigating"
    RESEARCHED_WITH_GAPS = "researched_with_gaps"
    RESEARCHED_VALIDATED = "researched_validated"
    EXPERIMENTING = "experimenting"
    ACTIVE_PROGRAM = "active_program"
    BLOCKED_MISSING_EVIDENCE = "blocked_missing_evidence"
    BLOCKED_MODEL_UNAVAILABLE = "blocked_model_unavailable"
    FAILED_QUALITY_GATE = "failed_quality_gate"
    SUPERSEDED = "superseded"
```

- [ ] **Step 4: Run repository and state tests**

Run: `python3 -m pytest tests/test_dossier_repository.py tests/test_dossier_state_machine.py -v`
Expected: PASS with identical observable behavior across available backends.

- [ ] **Step 5: Commit**

```bash
git add src/getinfo/dossiers tests/test_dossier_repository.py tests/test_dossier_state_machine.py
git commit -m "feat: add dossier domain and truthful state machine"
```

---

### Task 6: Migrate Existing Research State into Dossiers without Losing Provenance

**Files:**
- Create: `src/getinfo/dossiers/migration.py`
- Create: `scripts/migrate_legacy_research_state.py`
- Create: `tests/test_dossier_legacy_migration.py`
- Create: `docs/operations/dossier-migration.md`

**Interfaces:**
- Produces: `migrate_legacy_state(source_connection, repository, dry_run=True) -> MigrationReport`
- Consumes legacy topics, topic evidence, documents, analysis artifacts, hypotheses, experiments, reports, and StudyOS exports.

- [ ] **Step 1: Build a legacy fixture and failing migration test**

```python
def test_legacy_topic_migrates_to_one_dossier_with_links(legacy_db, dossier_repo) -> None:
    report = migrate_legacy_state(legacy_db, dossier_repo, dry_run=False)
    dossier = dossier_repo.get_by_legacy_ref("research_topic", "topic_world_models")
    assert dossier is not None
    assert report.migrated_dossiers == 1
    assert dossier_repo.count_evidence(dossier.id) == 2
    assert dossier_repo.count_hypotheses(dossier.id) == 1
    assert dossier_repo.count_outputs(dossier.id) == 1
```

- [ ] **Step 2: Implement deterministic identity and migration receipts**

IDs use a stable digest of legacy type and ID. The report records imported, skipped,
deduplicated, quarantined, and failed rows plus source/target counts and hashes.

- [ ] **Step 3: Dry-run against the current 791 MB local database**

Run: `python3 scripts/migrate_legacy_research_state.py --source data/runtime.sqlite --target artifacts/migration/dossier-preview.sqlite --dry-run`
Expected: no writes to `data/runtime.sqlite`; report distinguishes obvious test-generated records from production candidates.

- [ ] **Step 4: Run migration tests and commit**

```bash
python3 -m pytest tests/test_dossier_legacy_migration.py -v
git add src/getinfo/dossiers/migration.py scripts/migrate_legacy_research_state.py tests/test_dossier_legacy_migration.py docs/operations/dossier-migration.md
git commit -m "feat: migrate legacy research state into dossiers"
```

---

### Task 7: Build the Curated Source Universe, Original Reader, and Entity Profiles

**Files:**
- Create: `src/getinfo/sources/__init__.py`
- Create: `src/getinfo/sources/models.py`
- Create: `src/getinfo/sources/registry.py`
- Create: `src/getinfo/sources/identity.py`
- Create: `src/getinfo/sources/quality.py`
- Create: `src/getinfo/sources/discovery.py`
- Create: `src/getinfo/sources/profiles.py`
- Create: `src/getinfo/sources/coverage.py`
- Create: `src/getinfo/sources/capture_policy.py`
- Create: `src/getinfo/source_documents/repository.py`
- Create: `src/getinfo/source_documents/versioning.py`
- Create: `src/getinfo/source_documents/reader.py`
- Create: `src/getinfo/storage/migrations/0003_source_universe_v2.sql`
- Create: `config/source-universe-v2.yaml`
- Create: `config/source-quality-policy.yaml`
- Create: `config/profile-policy.yaml`
- Create: `config/capture-policy.yaml`
- Create: `tests/sources/test_source_lifecycle.py`
- Create: `tests/sources/test_identity_resolution.py`
- Create: `tests/sources/test_document_versioning.py`
- Create: `tests/sources/test_entity_profiles.py`
- Create: `tests/sources/test_source_discovery.py`
- Modify: `src/getinfo/source_manager/manager.py`
- Modify: `src/getinfo/intelligence/source_universe.py`

**Interfaces:**
- Produces: `Source`, `Channel`, `SourceQualityVector`, `SourceAdmissionDecision`, `CaptureReceipt`, `DocumentVersion`, and `EntityProfile`.
- Produces: `SourceUniverseService.admit`, `evaluate`, `discover`, `refresh`, `coverage`, `profile`, and `reader_document`.
- Consumed by collector intake, dossiers, dashboard, research operators, and foresight.

- [ ] **Step 1: Write governed source-lifecycle tests**

```python
def test_verified_official_feed_can_enter_high_trust_after_capture_check(service) -> None:
    candidate = source_candidate(
        source_type="official_research_blog",
        canonical_url="https://example.edu/lab/blog",
        identity_evidence=[canonical_lab_page()],
        capture_successes=3,
    )
    decision = service.evaluate(candidate)
    assert decision.target_status == "high_trust_active"
    assert decision.blockers == ()

def test_social_candidate_needs_cross_source_identity_evidence(service) -> None:
    candidate = source_candidate(source_type="x_account", identity_evidence=[self_claimed_bio()])
    decision = service.evaluate(candidate)
    assert decision.target_status == "probation"
    assert "insufficient_identity_evidence" in decision.blockers
```

- [ ] **Step 2: Implement vector quality instead of a popularity scalar**

```python
@dataclass(frozen=True)
class SourceQualityVector:
    identity_confidence: float
    authority: float
    originality: float
    information_density: float
    historical_value: float
    update_reliability: float
    capture_health: float
    uniqueness: float
    graph_support: float
    user_relevance: float
    noise_risk: float
    manipulation_risk: float
```

Admission policy maps this vector plus source type and evidence receipts to
`canonical_verified`, `high_trust_active`, `specialist_active`, `probation`,
`candidate`, `quarantined`, `rejected`, or `retired`. X likes, follower counts, or
Zhihu upvotes may be evidence features but never direct trust authority.

- [ ] **Step 3: Add versioned original-document storage and reader tests**

```python
def test_cleaning_never_overwrites_original(document_repository, captured_page) -> None:
    first = document_repository.store_capture(captured_page)
    clean = document_repository.store_clean_representation(
        document_id=first.document_id,
        cleaner_version="private-source-cleaner-v3",
        markdown="# Clean title\n\nReadable content",
    )
    assert document_repository.get_original(first.version_id).sha256 == captured_page.sha256
    assert clean.original_version_id == first.version_id

def test_changed_page_creates_version_and_semantic_diff(document_repository) -> None:
    v1 = document_repository.store_capture(capture("old method"))
    v2 = document_repository.store_capture(capture("new method and benchmark"))
    assert v2.version_number == v1.version_number + 1
    assert "benchmark" in document_repository.diff(v1.id, v2.id).added_text
```

Object payloads store original bytes/HTML/Markdown/media under a content-addressed path;
Postgres stores metadata, hashes, access scope, rights basis, capture method, author,
publisher, URL, time, blocks, and stable passage anchors. The private reader returns clean
content plus source/version metadata and an authorized raw toggle; it sanitizes executable
HTML and never serves browser credentials.

- [ ] **Step 4: Implement identity reconciliation and profile tests**

```python
def test_person_profile_merges_verified_multichannel_identity(profile_service) -> None:
    profile = profile_service.build("person_yanli_chuan")
    assert profile.canonical_identity
    assert {"homepage", "google_scholar", "linkedin", "x"} <= set(profile.channel_types)
    assert profile.affiliation_timeline
    assert all(channel.verification_status in {"verified", "probation"} for channel in profile.channels)

def test_profile_keeps_conflicting_affiliation_as_unresolved(profile_service) -> None:
    profile = profile_service.build_fixture("conflicting_affiliations")
    assert profile.unresolved_claims
    assert not profile.current_affiliation_from_unverified_social_bio
```

Profiles include identity/alias evidence, education/employment/affiliation timeline,
research topics, idea signatures, papers, citations, code, projects, talks, courses, blogs,
public channels, collaborators, recent changes, why tracked, and unresolved gaps. Lab and
organization profiles add programs, people movement, hiring, benchmarks, releases, patents,
grants, partnerships, capex, filings, and resource-allocation signals.

- [ ] **Step 5: Implement finance-specialist admission policy**

Primary financial evidence tiers are official filings, exchange/IR pages, financial
statements, earnings calls, central-bank releases, policy/tax documents, and investor
letters. Professional analysts and Seeking Alpha-style authors enter `specialist_active`
only after identity, expertise, citation quality, historical accuracy, reasoning
transparency, and promotional-noise evaluation. Anonymous price chatter and recycled news
remain quarantined.

- [ ] **Step 6: Implement graph-based expansion with bounded discovery**

```python
def discover_candidates(seed: EntityRef, graph: EvidenceGraph, budget: DiscoveryBudget) -> list[SourceCandidate]:
    """Expand only through evidenced coauthor, citation, affiliation, maintainer,
    invited-talk, lab-member, policy-author, verified-mention, or portfolio edges."""
```

Each candidate records discovery path, parent entity, evidence IDs, expected information
gain, source gap served, cost, and initial trust ceiling. Candidates cannot activate
themselves.

- [ ] **Step 7: Add adaptive freshness and coverage audit**

Coverage reports dimensions by entity, channel, source family, domain, geography, language,
historical depth, last successful capture, and missing canonical channel. High-priority
official sources refresh hourly/daily, active people/labs daily, profile expansion weekly,
and historical reconciliation monthly.

- [ ] **Step 8: Seed and verify the first high-quality universe**

Seed official AI labs, leading universities/labs, core conferences and paper indexes,
verified research people, developer opportunities, primary financial evidence, and a small
specialist analyst set. Existing 66 sources and 18 people migrate as candidates unless they
already carry sufficient canonical evidence and capture health.

- [ ] **Step 9: Run source-universe tests and commit**

```bash
python3 -m pytest tests/sources tests/test_source_manager.py tests/test_source_universe_neurons.py -v
git add src/getinfo/sources src/getinfo/source_documents src/getinfo/storage/migrations/0003_source_universe_v2.sql config/source-universe-v2.yaml config/source-quality-policy.yaml config/profile-policy.yaml config/capture-policy.yaml tests/sources src/getinfo/source_manager/manager.py src/getinfo/intelligence/source_universe.py
git commit -m "feat: add governed source universe and entity profiles"
```

---

### Task 8: Implement Model Capabilities, Drivers, and Provider Conformance

**Files:**
- Create: `src/getinfo/harness/__init__.py`
- Create: `src/getinfo/harness/capabilities.py`
- Create: `src/getinfo/harness/drivers.py`
- Create: `src/getinfo/harness/adapters/cpa.py`
- Create: `src/getinfo/harness/adapters/gemini.py`
- Create: `src/getinfo/harness/adapters/codex_cli.py`
- Create: `src/getinfo/harness/traces.py`
- Create: `tests/harness/test_driver_contract.py`
- Create: `tests/harness/test_provider_adapters.py`
- Create: `scripts/model_provider_smoke.py`
- Modify: `config/research-agents.yaml`

**Interfaces:**
- Produces: `ModelDriver.capabilities()`, `generate_json()`, `healthcheck()`, and `estimate()`.
- Produces: `ModelRegistry.select(requirements, policy) -> ModelRoute`.

- [ ] **Step 1: Write a provider-independent contract test**

```python
class ModelDriver(Protocol):
    def capabilities(self) -> ModelCapabilities: ...
    def generate_json(self, request: ModelRequest) -> ModelResponse: ...
    def healthcheck(self) -> ProviderHealth: ...
    def estimate(self, request: ModelRequest) -> CostEstimate: ...

def test_driver_never_returns_pass_for_fallback(fake_driver: ModelDriver) -> None:
    response = fake_driver.generate_json(request)
    assert response.status in {"completed", "blocked", "failed"}
    assert not (response.status == "completed" and response.fallback_used)
```

- [ ] **Step 2: Implement adapters by wrapping proven transport code**

Move transport and response parsing out of `intelligence/ai_agents.py`; keep a temporary compatibility wrapper so existing contracts still run during migration.

- [ ] **Step 3: Add capability-based routing**

```python
@dataclass(frozen=True)
class CapabilityRequirements:
    minimum_reasoning_tier: Literal["low", "mid", "high", "xhigh"]
    requires_structured_output: bool = True
    requires_tools: frozenset[str] = frozenset()
    requires_multimodal: bool = False
    requires_vision_input: bool = False
    requires_image_generation: bool = False
    minimum_context_tokens: int = 0
```

Selection must consider availability, capability, recent success, budget, and escalation policy; it must not silently substitute an incompatible model.

The conformance suite must include a `single_strong_model` route proving that one driver with
reasoning, tools, vision input, and structured output can execute the complete cognitive workflow.
Image generation and visual review are separate capabilities: a route may support one without the
other. If image generation is unavailable on the programmable VPS route, deterministic graph
rendering remains available and generated media is queued for an interactive/local capability
instead of being silently omitted.

- [ ] **Step 4: Run mocked conformance and one explicit live smoke test**

Run: `python3 -m pytest tests/harness/test_driver_contract.py tests/harness/test_provider_adapters.py -v`
Expected: PASS with mocked CPA/Gemini/Codex responses.

Live run: `python3 scripts/model_provider_smoke.py --profile vps_public --agent critic --no-content-log`
Expected: one provider returns valid structured JSON, or the command returns explicit `blocked_model_unavailable`; HTTP 503 cannot pass.

- [ ] **Step 5: Commit**

```bash
git add src/getinfo/harness tests/harness config/research-agents.yaml src/getinfo/intelligence/ai_agents.py
git commit -m "feat: add model-agnostic capability drivers"
```

---

### Task 9: Implement Research Contracts, Blackboard, Context Receipts, and Dynamic Orchestration

**Files:**
- Create: `src/getinfo/harness/contracts.py`
- Create: `src/getinfo/harness/blackboard.py`
- Create: `src/getinfo/harness/context.py`
- Create: `src/getinfo/harness/orchestrator.py`
- Create: `src/getinfo/harness/evaluator.py`
- Create: `tests/harness/test_blackboard.py`
- Create: `tests/harness/test_orchestrator.py`
- Create: `config/research-contracts.yaml`

**Interfaces:**
- Produces: `ResearchContract`, `ContextEnvelope`, `ContextReceipt`, `TaskNode`, `TaskGraph`, and `EvaluationDecision`.
- Consumes dossier snapshots and ModelRegistry.

- [ ] **Step 1: Write shared-context and drift tests**

```python
def test_worker_must_return_matching_context_receipt(orchestrator, dossier) -> None:
    result = orchestrator.execute(contract, dossier)
    bad = result.worker_outputs[0].model_copy(update={"context_id": "wrong"})
    decision = evaluate_worker_output(bad, result.context_envelopes[0])
    assert decision.status == "failed_quality_gate"
    assert "context_id_mismatch" in decision.blockers
```

- [ ] **Step 2: Implement append-only blackboard facts and scoped context allocation**

```python
class ResearchBlackboard:
    def append_observation(self, observation: Observation) -> int: ...
    def snapshot(self, dossier_id: str, sequence_no: int | None = None) -> BlackboardSnapshot: ...
    def allocate(self, task: TaskNode, budget: ContextBudget) -> ContextEnvelope: ...
```

Workers may return `needs_more_context` or a `ChildWorkflowRequest`; only the orchestrator may create child tasks.

- [ ] **Step 3: Implement dynamic graph limits and resume**

Enforce maximum depth, task count, wall time, model cost, tool permissions, and evidence scope. Persist every task state so a stopped run resumes from the same dossier and blackboard sequence.

- [ ] **Step 4: Run harness tests and commit**

```bash
python3 -m pytest tests/harness/test_blackboard.py tests/harness/test_orchestrator.py tests/test_context_allocator.py tests/test_agent_quality_loop.py -v
git add src/getinfo/harness tests/harness config/research-contracts.yaml
git commit -m "feat: add shared-context research orchestration"
```

---

### Task 10: Replace False Multi-Round Exploration with Evidence-Gain Investigation

**Files:**
- Create: `src/getinfo/investigation/__init__.py`
- Create: `src/getinfo/investigation/planner.py`
- Create: `src/getinfo/investigation/evidence_gain.py`
- Create: `src/getinfo/investigation/loop.py`
- Create: `src/getinfo/investigation/synthesis.py`
- Create: `tests/investigation/test_evidence_gain.py`
- Create: `tests/investigation/test_investigation_loop.py`
- Modify: `src/getinfo/intelligence/exploration_loop.py`

**Interfaces:**
- Produces: `InvestigationLoop.run(dossier_id, contract) -> InvestigationReceipt`.
- Produces evidence-gain, source-diversity, contradiction, unresolved-gap, and convergence metrics.

- [ ] **Step 1: Reproduce the July 10 false-success case as a failing fixture**

```python
def test_repeated_seed_and_failed_critic_cannot_complete(investigation_loop) -> None:
    receipt = investigation_loop.run_fixture("single_seed_all_ai_503")
    assert receipt.status == "blocked_model_unavailable"
    assert receipt.independent_source_count == 1
    assert receipt.evidence_gain == 0
    assert receipt.completed_task_count == 0
```

- [ ] **Step 2: Implement canonical source-family diversity and evidence gain**

```python
def evidence_gain(previous: EvidenceSet, current: EvidenceSet) -> EvidenceGain:
    return EvidenceGain(
        new_independent_sources=len(current.source_families - previous.source_families),
        new_supported_claims=len(current.supported_claims - previous.supported_claims),
        resolved_critical_gaps=len(previous.critical_gaps - current.critical_gaps),
        new_contradictions=len(current.contradictions - previous.contradictions),
    )
```

- [ ] **Step 3: Implement stop and completion rules**

`completed_validated` requires successful synthesis and critic receipts, at least three independent source families for Golden research, no unresolved critical grounding gap, and positive evidence gain. Budget exhaustion becomes `deferred_budget`; provider failure becomes blocked.

- [ ] **Step 4: Keep the legacy exploration interface as an adapter**

Existing contracts call the new loop and translate only explicit statuses; remove the fallback path that currently increments completed counts.

- [ ] **Step 5: Run regression tests and commit**

```bash
python3 -m pytest tests/investigation tests/test_deep_research_simulation.py tests/test_exploration_scheduler.py -v
git add src/getinfo/investigation src/getinfo/intelligence/exploration_loop.py tests/investigation
git commit -m "fix: require evidence gain for completed research"
```

---

### Task 11: Turn Expert Lenses into Retrieved Research Operators

**Files:**
- Create: `src/getinfo/harness/research_operators.py`
- Modify: `src/getinfo/intelligence/expert_corpus.py`
- Modify: `src/getinfo/intelligence/expert_lens_rag.py`
- Modify: `config/expert-lens-profiles.yaml`
- Create: `tests/harness/test_research_operators.py`
- Create: `tests/fixtures/expert_corpus/`

**Interfaces:**
- Produces: `ResearchOperator`, `OperatorEvidence`, `OperatorSelection`, and `OperatorContribution`.
- Produces neutral baseline plus 3-6 evidence-backed operator tasks.

- [ ] **Step 1: Write non-persona and distinct-contribution tests**

```python
def test_operator_prompt_uses_public_method_evidence_not_identity(operator_prompt: str) -> None:
    assert "You are Yann LeCun" not in operator_prompt
    assert "Use the following verified research operators" in operator_prompt

def test_three_operators_produce_different_research_objects(result) -> None:
    kinds = {contribution.research_object_kind for contribution in result.contributions}
    assert len(kinds) >= 3
    assert all(contribution.evidence_chunk_ids for contribution in result.contributions)
```

- [ ] **Step 2: Implement operator extraction and retrieval**

Each operator stores long-term questions, method patterns, objections, evaluation standards, experiment habits, representative evidence chunks, validity dates, and confidence. Retrieval ranks topic relevance, evidence trust, temporal relevance, and contribution diversity.

- [ ] **Step 3: Implement evidence-backed cross-operator debate**

The debate contract must produce consensus, disagreements, rejected claims, blind spots, combined experiments, and next questions. A contribution without corpus evidence is excluded rather than repaired with generic text.

- [ ] **Step 4: Run tests and commit**

```bash
python3 -m pytest tests/harness/test_research_operators.py tests/test_expert_corpus.py tests/test_expert_lens_rag.py -v
git add src/getinfo/harness/research_operators.py src/getinfo/intelligence/expert_corpus.py src/getinfo/intelligence/expert_lens_rag.py config/expert-lens-profiles.yaml tests
git commit -m "feat: replace persona lenses with research operators"
```

---

### Task 12: Implement the Frontier Foresight Layer and Forecast Ledger

**Files:**
- Create: `src/getinfo/foresight/__init__.py`
- Create: `src/getinfo/foresight/trajectories.py`
- Create: `src/getinfo/foresight/convergence.py`
- Create: `src/getinfo/foresight/opportunities.py`
- Create: `src/getinfo/foresight/forecasts.py`
- Create: `src/getinfo/foresight/actions.py`
- Create: `tests/foresight/test_forecast_ledger.py`
- Create: `tests/foresight/test_opportunity_detection.py`
- Create: `config/foresight-policy.yaml`

**Interfaces:**
- Produces: `Trajectory`, `ConvergenceSignal`, `OpportunityVector`, `ForecastEntry`, and `CompiledAction`.
- Consumes dossier timeline, graph changes, evidence, hypotheses, experiments, and user research profile.

- [ ] **Step 1: Write forecast validity and scoring tests**

```python
def test_forecast_requires_horizon_triggers_and_falsifiers() -> None:
    with pytest.raises(InvalidForecast):
        ForecastEntry(
            statement="World models will matter",
            probability=0.7,
            evidence_ids=["ev_1"],
            horizon=None,
            confirmation_triggers=[],
            disconfirming_evidence=[],
        )

def test_resolved_forecast_records_brier_score(repository) -> None:
    forecast = repository.add_forecast(valid_forecast(probability=0.7))
    result = repository.resolve_forecast(forecast.id, outcome=True)
    assert result.brier_score == pytest.approx(0.09)
```

- [ ] **Step 2: Implement trajectory and convergence records**

```python
@dataclass(frozen=True)
class Trajectory:
    dossier_id: str
    window_days: int
    direction: Literal["accelerating", "stable", "decelerating", "fragmenting", "unclear"]
    evidence_ids: tuple[str, ...]
    change_points: tuple[ChangePoint, ...]
    uncertainty: float
```

Convergence requires independent labs, projects, or fields and cannot be inferred from repeated reposts of one source.

- [ ] **Step 3: Implement opportunity and action compilation**

Every `OpportunityVector` records opportunity type, why now, enabling changes, competition, prerequisites, expected value, uncertainty, evidence, and expiry. `ActionCompiler` maps it to bounded `research`, `learning`, `build`, `competition`, or `monitor` tasks.

- [ ] **Step 4: Add forecast outcome review**

A scheduled review marks forecasts `pending`, `confirmed`, `disconfirmed`, `expired_unresolved`, or `superseded`; it updates calibration metrics by domain and horizon and never rewrites the original statement.

- [ ] **Step 5: Run tests and commit**

```bash
python3 -m pytest tests/foresight -v
git add src/getinfo/foresight tests/foresight config/foresight-policy.yaml
git commit -m "feat: add evidence-backed frontier foresight"
```

---

### Task 13: Bind Hypotheses and Experiments to Dossiers and Real Metrics

**Files:**
- Create: `src/getinfo/experiments/__init__.py`
- Create: `src/getinfo/experiments/models.py`
- Create: `src/getinfo/experiments/compiler.py`
- Create: `src/getinfo/experiments/runners.py`
- Create: `src/getinfo/experiments/evaluator.py`
- Create: `src/getinfo/experiments/external_compute.py`
- Modify: `src/getinfo/intelligence/experiment_executor.py`
- Modify: `src/getinfo/intelligence/experiment_decision_loop.py`
- Create: `tests/experiments/test_experiment_lifecycle.py`
- Create: `tests/experiments/test_external_compute_guardrails.py`

**Interfaces:**
- Produces: `ExperimentBlueprint`, `ExperimentRun`, `MetricObservation`, `ExperimentDecision`.
- Produces: `ExperimentRunner` protocol with local sandbox and external-compute adapters.

- [ ] **Step 1: Write end-to-end experiment lifecycle test**

```python
def test_hypothesis_compiles_runs_and_records_decision(experiment_service, dossier) -> None:
    hypothesis = dossier.add_hypothesis(
        statement="A verifier reduces false completion on long tasks",
        falsifier="Verifier and no-verifier conditions have indistinguishable false-completion rates",
    )
    blueprint = experiment_service.compile(hypothesis, tier="smoke_test")
    run = experiment_service.execute(blueprint)
    decision = experiment_service.evaluate(run)
    assert run.baseline_ref
    assert run.candidate_ref
    assert run.metric_observations
    assert decision.kind in {"keep_proposal", "revert_recommended", "needs_review"}
```

- [ ] **Step 2: Implement strict experiment records**

```python
@dataclass(frozen=True)
class ExperimentBlueprint:
    id: str
    dossier_id: str
    hypothesis_id: str
    tier: Literal["smoke_test", "reproduction", "extension", "ablation", "benchmark", "system_build"]
    dataset_manifest: str
    baseline_spec: dict[str, Any]
    candidate_spec: dict[str, Any]
    metrics: tuple[MetricSpec, ...]
    compute_budget: ComputeBudget
    falsification_rule: str
```

Blueprints missing a real baseline, metric, dataset/task manifest, or falsification rule remain blocked.

- [ ] **Step 3: Add runner capability negotiation**

The local VPS permits deterministic metrics and bounded CPU sandboxes. GPU, long-running, paid-cloud, browser-login, or network-sensitive runs compile an `ExternalComputeRequest` and require an approved compute adapter and budget receipt.

- [ ] **Step 4: Migrate existing experiment records and reject synthetic runs**

Existing rows are classified as `measured`, `planned_only`, `fixture`, `synthetic`, or `unverifiable`; only measured runs contribute to dossier conclusions.

- [ ] **Step 5: Run tests and commit**

```bash
python3 -m pytest tests/experiments tests/test_experiment_executor.py tests/test_experiment_decision_loop.py -v
git add src/getinfo/experiments src/getinfo/intelligence/experiment_executor.py src/getinfo/intelligence/experiment_decision_loop.py tests/experiments
git commit -m "feat: close dossier experiment lifecycle"
```

---

### Task 14: Build the Golden Dossier Benchmark and First Complete Dossier

**Files:**
- Create: `config/golden-dossiers.yaml`
- Create: `src/getinfo/dossiers/golden_benchmark.py`
- Create: `scripts/run_golden_dossier.py`
- Create: `scripts/evaluate_golden_dossier.py`
- Create: `tests/golden/test_golden_dossier_acceptance.py`
- Create: `tests/fixtures/golden/`
- Create: `docs/research/golden-dossier-benchmark.md`

**Interfaces:**
- Produces: `GoldenDossierEvaluation` with grounding, investigation, invention, experiment, foresight, and output sections.
- Consumed by model conformance and self-evolution canary checks.

- [ ] **Step 1: Define the five benchmark cases**

```yaml
cases:
  - id: formal_reasoning_proof
    title: Formal mathematics proof development and reasoning research
  - id: world_labs_trajectory
    title: World Labs world-model trajectory and reproducible directions
  - id: kernel_design_autoresearch
    title: Kernel Design Agent, Humanize, and AutoResearch methodology
  - id: coding_agent_resource_allocation
    title: Codex and Claude capability changes as lab strategy evidence
  - id: ai_layoffs_macro_policy
    title: AI layoffs across technology, tax, rates, and capital allocation
```

- [ ] **Step 2: Write the failing acceptance test**

```python
def test_golden_dossier_requires_real_research_and_experiment(evaluation) -> None:
    assert evaluation.independent_source_families >= 3
    assert evaluation.full_document_count >= 2
    assert evaluation.question_tree_depth >= 2
    assert evaluation.falsifiable_hypothesis_count >= 3
    assert evaluation.measured_experiment_count >= 1
    assert evaluation.forecast_with_falsifier_count >= 1
    assert evaluation.paper_atlas_evidence_coverage >= 0.95
    assert evaluation.formal_artifact_review_rounds >= 2
    assert evaluation.critical_visual_blocker_count == 0
    assert evaluation.synthetic_fallback_count == 0
    assert evaluation.output_parity_status == "pass"
```

- [ ] **Step 3: Implement benchmark evaluation and fixture-only CI path**

CI uses lawful saved fixtures and mocked model outputs. A separate live command uses current providers and web tools; fixture success cannot substitute for live Golden Dossier acceptance.

- [ ] **Step 4: Run the first live Golden Dossier**

Run: `python3 scripts/run_golden_dossier.py --case kernel_design_autoresearch --mode live --profile vps_public --output artifacts/golden/`
Expected: either a complete dossier meeting acceptance or a precise blocked receipt; no fallback prose is rendered.

- [ ] **Step 5: Produce the user checkpoint artifact**

Render Dashboard preview, HTML, Markdown, Obsidian draft, Paper Atlas, evidence manifest,
experiment result, multimodal review history, and evaluation receipt. Pause for the first Golden
Dossier review before using its rubric as the default production gate.

- [ ] **Step 6: Commit**

```bash
git add config/golden-dossiers.yaml src/getinfo/dossiers/golden_benchmark.py scripts/run_golden_dossier.py scripts/evaluate_golden_dossier.py tests/golden tests/fixtures/golden docs/research/golden-dossier-benchmark.md
git commit -m "feat: add Golden Dossier research benchmark"
```

---

### Task 15: Add the FastAPI Control-Plane API

**Files:**
- Create: `src/getinfo/api/__init__.py`
- Create: `src/getinfo/api/app.py`
- Create: `src/getinfo/api/dependencies.py`
- Create: `src/getinfo/api/schemas.py`
- Create: `src/getinfo/api/routes/overview.py`
- Create: `src/getinfo/api/routes/sources.py`
- Create: `src/getinfo/api/routes/profiles.py`
- Create: `src/getinfo/api/routes/dossiers.py`
- Create: `src/getinfo/api/routes/research_runs.py`
- Create: `src/getinfo/api/routes/graph.py`
- Create: `src/getinfo/api/routes/paper_atlas.py`
- Create: `src/getinfo/api/routes/multimodal_review.py`
- Create: `src/getinfo/api/routes/experiments.py`
- Create: `src/getinfo/api/routes/foresight.py`
- Create: `src/getinfo/api/routes/outputs.py`
- Create: `src/getinfo/api/routes/agents.py`
- Create: `src/getinfo/api/routes/operations.py`
- Create: `tests/api/test_api_contract.py`
- Modify: `pyproject.toml`

**Interfaces:**
- Produces versioned `/api/v1` read APIs plus explicit action endpoints requiring CSRF/auth and policy receipts.
- Consumes repositories and runtime health through dependency injection.

- [ ] **Step 1: Write API contract tests**

```python
def test_overview_exposes_truthful_runtime_state(client: TestClient) -> None:
    response = client.get("/api/v1/overview")
    assert response.status_code == 200
    payload = response.json()
    assert {"runtime", "alerts", "active_dossiers", "research_budget", "latest_outputs"} <= payload.keys()

def test_dossier_detail_has_consistent_workspace_sections(client: TestClient, dossier_id: str) -> None:
    payload = client.get(f"/api/v1/dossiers/{dossier_id}").json()
    assert {"summary", "evidence", "timeline", "graph", "paper_atlas", "questions", "hypotheses", "experiments", "forecasts", "review_history", "outputs", "actions"} <= payload.keys()

def test_original_reader_preserves_provenance_and_versions(client: TestClient, document_id: str) -> None:
    payload = client.get(f"/api/v1/sources/documents/{document_id}").json()
    assert {"clean_content", "source_url", "author", "captured_at", "content_hash", "capture_method", "access_scope", "versions"} <= payload.keys()

def test_person_profile_exposes_verified_channels_and_history(client: TestClient, person_id: str) -> None:
    payload = client.get(f"/api/v1/profiles/people/{person_id}").json()
    assert {"identity", "channels", "affiliation_timeline", "research_topics", "works", "graph", "recent_changes", "why_tracked", "unresolved_claims"} <= payload.keys()
```

- [ ] **Step 2: Add dependencies and application factory**

```python
def create_app(runtime_context: RuntimeContext | None = None) -> FastAPI:
    app = FastAPI(title="GetInformation Control Plane", version="1.0")
    app.state.runtime_context = runtime_context or RuntimeContext.from_environment(Path.cwd())
    register_routes(app)
    return app
```

- [ ] **Step 3: Add bounded pagination, filtering, and error envelopes**

Every list endpoint uses cursor pagination. Provider/database failures return an explicit degraded health state; the API never waits indefinitely for live research work.

- [ ] **Step 4: Add `/healthz`, `/readyz`, and OpenAPI snapshot tests**

Run: `python3 -m pytest tests/api -v`
Expected: PASS with temporary repository dependencies and stable OpenAPI snapshot.

- [ ] **Step 5: Commit**

```bash
git add src/getinfo/api tests/api pyproject.toml
git commit -m "feat: add control-plane API"
```

---

### Task 16: Build the Unified Research Control Console

**Files:**
- Create: `webui/package.json`
- Create: `webui/package-lock.json`
- Create: `webui/vite.config.ts`
- Create: `webui/tsconfig.json`
- Create: `webui/src/main.tsx`
- Create: `webui/src/app/App.tsx`
- Create: `webui/src/app/router.tsx`
- Create: `webui/src/styles/tokens.css`
- Create: `webui/src/styles/global.css`
- Create: `webui/src/api/client.ts`
- Create: `webui/src/pages/OverviewPage.tsx`
- Create: `webui/src/pages/SourcesPage.tsx`
- Create: `webui/src/pages/SourceReaderPage.tsx`
- Create: `webui/src/pages/ProfilesPage.tsx`
- Create: `webui/src/pages/PersonProfilePage.tsx`
- Create: `webui/src/pages/OrganizationProfilePage.tsx`
- Create: `webui/src/pages/DossiersPage.tsx`
- Create: `webui/src/pages/DossierWorkspacePage.tsx`
- Create: `webui/src/pages/ResearchRunsPage.tsx`
- Create: `webui/src/pages/GraphPage.tsx`
- Create: `webui/src/pages/PaperAtlasPage.tsx`
- Create: `webui/src/pages/MultimodalReviewPage.tsx`
- Create: `webui/src/pages/ExperimentsPage.tsx`
- Create: `webui/src/pages/ForesightPage.tsx`
- Create: `webui/src/pages/OutputsPage.tsx`
- Create: `webui/src/pages/AgentsPage.tsx`
- Create: `webui/src/pages/OperationsPage.tsx`
- Create: `webui/src/pages/SettingsPage.tsx`
- Create: `webui/tests/`
- Create: `webui/e2e/control-console.spec.ts`
- Modify: `src/getinfo/api/app.py`

**Interfaces:**
- Consumes `/api/v1` only; no page reads SQLite/Postgres directly.
- Produces a static build served under `/app` by FastAPI.

- [ ] **Step 1: Add shell and route tests**

```tsx
it("keeps all primary control-plane routes available", () => {
  render(<App />, { wrapper: testRouter("/dossiers") });
  expect(screen.getByRole("navigation")).toBeVisible();
  expect(screen.getByText("Dossiers")).toHaveAttribute("aria-current", "page");
});
```

- [ ] **Step 2: Implement stable layout and design tokens**

Use Harding Text for research prose, JetBrains Mono for data/code, neutral backgrounds, zero negative letter spacing, 8 px maximum card radius, stable grid tracks, muted semantic colors, and icon-based controls with tooltips.

- [ ] **Step 3: Implement dossier workspace first**

The first complete page contains header/thesis, maturity timeline, evidence reader, graph context,
embedded Paper Atlas, question tree, research rounds, hypotheses, experiments, forecasts, review
history, outputs, and action queue. Other pages reuse these primitives rather than invent separate
card systems.

- [ ] **Step 4: Implement source library, original reader, and entity profiles**

The source library shows trust lifecycle, quality vector, channels, capture health,
historical coverage, admission evidence, and expansion path. The original reader defaults
to clean content and provides provenance, media, stable passage anchors, version diff, graph
links, and an authorized raw toggle. Person/lab/organization pages combine identity,
timeline, channels, works, research methods, collaborators, recent changes, resource
signals, and connected dossiers.

- [ ] **Step 5: Implement operations and agent trace views**

Show disk, database, schedules, failed units, provider health, model routes, task graph, context receipts, evidence IDs, retries, cost/latency, and truthful blocker status.

The Paper Atlas page supports focused lineage, field landscape, timeline, method anatomy,
comparison matrix, people/lab overlay, experiment path, and opportunity views. Every edge opens a
`why connected` drawer with evidence receipts. The Multimodal Review page compares candidates and
revision rounds without presenting generated media as evidence.

- [ ] **Step 6: Run component and production-build checks**

```bash
cd webui
npm ci
npm run test
npm run build
```

Expected: all Vitest tests pass and `dist/` builds without warnings treated as errors.

- [ ] **Step 7: Run visual QA and user checkpoint**

Run Playwright at 1440x900, 900x900, and 390x844. Verify no overlaps, clipped labels,
empty-state breakage, nested cards, unreadable research text, malformed graph labels, or missing
edge explanations. Run the multimodal screenshot critic after deterministic checks and revise up
to the configured limit. Present light and dark screenshots for the dashboard visual checkpoint.

- [ ] **Step 8: Commit**

```bash
git add webui src/getinfo/api/app.py
git commit -m "feat: build unified research control console"
```

---

### Task 17: Replace Monolithic Reporting with Dossier Renderers

**Files:**
- Create: `src/getinfo/renderers/__init__.py`
- Create: `src/getinfo/renderers/shared.py`
- Create: `src/getinfo/renderers/dossier_markdown.py`
- Create: `src/getinfo/renderers/dossier_html.py`
- Create: `src/getinfo/renderers/daily_delta.py`
- Create: `src/getinfo/renderers/entity_profile.py`
- Create: `src/getinfo/renderers/paper_atlas.py`
- Create: `src/getinfo/renderers/multimodal.py`
- Create: `src/getinfo/renderers/templates/dossier.html.j2`
- Create: `tests/renderers/test_renderer_parity.py`
- Create: `tests/renderers/test_no_synthetic_fallback.py`
- Modify: `src/getinfo/reporting/family.py`
- Modify: `config/output-products.yaml`

**Interfaces:**
- Produces: `DossierSnapshot -> RenderedOutput` for `obsidian_markdown`, `portable_markdown`, `html`, and `daily_delta`.
- Consumes only validated dossier snapshots.

- [ ] **Step 1: Write semantic parity tests**

```python
def test_html_markdown_and_obsidian_share_claims_and_sources(snapshot) -> None:
    outputs = render_all(snapshot)
    for output in outputs:
        assert set(output.claim_ids) == set(snapshot.published_claim_ids)
        assert set(output.source_links) == set(snapshot.published_source_links)

def test_renderer_refuses_unvalidated_or_fallback_snapshot(snapshot) -> None:
    snapshot.research_receipt.model_status = "fallback"
    with pytest.raises(UnrenderableDossier):
        render_html(snapshot)
```

- [ ] **Step 2: Implement shared semantic sections**

Render thesis, delta, evidence, mechanism, lineage, Paper Atlas, people/labs, contradictions,
hypotheses, experiments, foresight, learning/actions, uncertainty, and sources from structured
fields. Renderers may change presentation but may not invent analysis.

Entity profile renderers use the same verified identity, channels, timeline, works,
research-method, graph, recent-change, and unresolved-claim records as the Dashboard.

- [ ] **Step 3: Implement professional HTML article**

Include a reading rail, evidence media, citation popovers, expandable original excerpts, timeline,
interactive Paper Atlas, experiment tables, generated explanatory media labels, review history,
print stylesheet, and accessible responsive typography. Avoid marketing hero layouts and
decorative cards.

- [ ] **Step 4: Migrate only three first-class products**

Keep `ai_daily_brief_obsidian_private`, `research_brief`, and `ai_daily_brief_en` as compatibility aliases backed by dossier renderers. Mark other legacy products deprecated until they have a real consumer and parity test.

- [ ] **Step 5: Run tests, visual HTML QA, and commit**

```bash
python3 -m pytest tests/renderers tests/test_report_family.py -v
git add src/getinfo/renderers src/getinfo/reporting/family.py config/output-products.yaml tests/renderers
git commit -m "refactor: render outputs from validated dossiers"
```

---

### Task 18: Integrate StudyOS, Zotero, and Sanitized Private GitHub Workflows

**Files:**
- Create: `src/getinfo/integrations/__init__.py`
- Create: `src/getinfo/integrations/studyos.py`
- Create: `src/getinfo/integrations/zotero.py`
- Create: `src/getinfo/integrations/github.py`
- Create: `config/integrations.yaml`
- Create: `tests/integrations/test_studyos_routing.py`
- Create: `tests/integrations/test_github_sanitization.py`
- Modify: `src/getinfo/studyos/draft_queue.py`
- Create: `docs/operations/studyos-github-integration.md`

**Interfaces:**
- Produces `StudyOSExportManifest`, `ZoteroSyncRecord`, and `GitHubSyncManifest`.
- Never writes a promoted StudyOS path or pushes Git without policy approval.

- [ ] **Step 1: Write routing and secret-leak tests**

```python
def test_research_dossier_routes_to_getinformation_inbox_first(integration, dossier) -> None:
    result = integration.export(dossier)
    assert result.path.is_relative_to(Path("/Users/mengqingliu/StudyOS/_Inbox/GetInformation"))
    assert result.frontmatter["dossier_id"] == dossier.id

def test_github_manifest_excludes_private_and_secret_material(builder, dossier) -> None:
    manifest = builder.build(dossier)
    assert not any(item.privacy_scope == "private_personalized" for item in manifest.items)
    assert not any(token in item.path for item in manifest.items for token in ("auth.json", "Cookies", ".env", ".sqlite"))
```

- [ ] **Step 2: Implement StudyOS route mapping**

Use the existing directories `Research/AI`, `Research/Papers`, `Research/Research_Methods`, `Research/Workspaces/Experiments`, `Learning`, `Project/AI_Workflow`, `Project/Tech_Finance_AI`, `_Wiki/Sources`, and `_Wiki/Maps`. Promotion writes a proposal manifest first; the canonical source file is never duplicated.

- [ ] **Step 3: Implement Zotero metadata adapter**

Synchronize DOI/arXiv ID, title, authors, year, citekey, canonical PDF path, dossier ID, reading state, and StudyOS note path. Missing Zotero credentials or API availability creates a handoff record and does not block research.

- [ ] **Step 4: Implement sanitized GitHub manifest and future remote handoff**

The adapter stages only code, configuration, tests, docs, sanitized fixtures, benchmark results, and experiment manifests. It writes a remote-setup handoff until the user supplies the private repository URL.

- [ ] **Step 5: Run tests and commit**

```bash
python3 -m pytest tests/integrations tests/test_studyos_draft_queue.py -v
git add src/getinfo/integrations src/getinfo/studyos/draft_queue.py config/integrations.yaml tests/integrations docs/operations/studyos-github-integration.md
git commit -m "feat: integrate dossiers with StudyOS and private Git workflows"
```

---

### Task 19: Reconnect Collectors and Scheduling through Dossier Intake

**Files:**
- Create: `src/getinfo/dossiers/intake.py`
- Create: `src/getinfo/runtime/dossier_scheduler.py`
- Create: `contracts/dossier-sensing.yaml`
- Create: `contracts/dossier-investigation.yaml`
- Create: `contracts/dossier-daily-delta.yaml`
- Create: `contracts/dossier-foresight-review.yaml`
- Create: `contracts/dossier-experiment.yaml`
- Modify: `config/schedules.yaml`
- Modify: `systemd/getinfo-*.service`
- Modify: `systemd/getinfo-*.timer`
- Create: `tests/test_dossier_intake.py`
- Create: `tests/test_dossier_scheduler.py`

**Interfaces:**
- Produces: `DossierIntakeDecision` from normalized evidence and graph changes.
- Schedules work by dossier priority, freshness, unresolved gaps, opportunity value, and budget.

- [ ] **Step 1: Write intake tests**

```python
def test_duplicate_signal_updates_existing_dossier(intake, existing_dossier, signal) -> None:
    decision = intake.route(signal)
    assert decision.action == "attach_evidence"
    assert decision.dossier_id == existing_dossier.id

def test_private_signal_cannot_create_public_fact(intake, private_signal) -> None:
    decision = intake.route(private_signal)
    assert decision.privacy_scope == "private_personalized"
    assert decision.allowed_claim_types == {"private_prior", "commentary"}
```

- [ ] **Step 2: Route existing collectors through dossier intake**

Collectors still emit raw events, normalized events, documents, chunks, provenance, and health. Intake attaches evidence, updates a dossier, or creates a candidate dossier; it does not render reports.

Every collector source and channel must already exist in the governed source universe or
enter through a candidate admission receipt. Successful collection updates capture health,
document version history, profile freshness, and coverage; it cannot silently create an
active trusted source.

- [ ] **Step 3: Replace overlapping timers with five bounded schedules**

Use sensing, investigation, daily delta, foresight review, experiment, plus backup/health. Remove duplicate legacy timers only after equivalent receipts and rollback instructions exist.

- [ ] **Step 4: Run scheduling tests and a no-AI dry run**

Run: `python3 -m pytest tests/test_dossier_intake.py tests/test_dossier_scheduler.py tests/test_systemd_runtime.py -v`
Dry run: `python3 scripts/run_contract.py --contract contracts/dossier-sensing.yaml --dry-run`
Expected: candidate/attach decisions and no final report generation.

- [ ] **Step 5: Commit**

```bash
git add src/getinfo/dossiers/intake.py src/getinfo/runtime/dossier_scheduler.py contracts config/schedules.yaml systemd tests/test_dossier_intake.py tests/test_dossier_scheduler.py
git commit -m "refactor: schedule research through dossier intake"
```

---

### Task 20: Implement Long-Term Evolution, Technology Radar, and Canary Promotion

**Files:**
- Create: `src/getinfo/evolution/__init__.py`
- Create: `src/getinfo/evolution/technology_radar.py`
- Create: `src/getinfo/evolution/canary.py`
- Create: `src/getinfo/evolution/promotion.py`
- Create: `src/getinfo/evolution/version_registry.py`
- Create: `config/technology-radar.yaml`
- Create: `tests/evolution/test_canary_promotion.py`
- Create: `tests/evolution/test_version_registry.py`
- Modify: `src/getinfo/intelligence/autoresearch_recommender.py`
- Modify: `src/getinfo/intelligence/autoresearch_patch_execution.py`

**Interfaces:**
- Produces versioned `SystemCandidate`, `CanaryEvaluation`, `PromotionDecision`, and `TechnologyRadarEntry`.
- Consumes Golden Dossiers, production health, feedback, cost, forecasts, and experiment results.

- [ ] **Step 1: Write rollback and promotion tests**

```python
def test_candidate_requires_measured_improvement_and_rollback(canary_runner, candidate) -> None:
    result = canary_runner.evaluate(candidate)
    assert result.baseline_version
    assert result.candidate_version
    assert result.rollback_plan
    assert result.decision != "promote" unless result.minimum_delta_met and result.no_guardrail_regression
```

- [ ] **Step 2: Implement version registry**

Version model drivers, prompt bundles, rubrics, source policies, research operators, schemas, renderers, and tool adapters. Every run receipt records exact versions; superseding a version does not erase it.

- [ ] **Step 3: Implement technology radar**

Track new models, tools, agent methods, search providers, databases, rendering approaches, and compute systems with evidence, relevance, adoption hypothesis, evaluation task, result, and disposition. Radar discoveries create experiments, not automatic upgrades.

- [ ] **Step 4: Bind AutoResearch to Golden Dossier canaries**

Candidate patches run isolated tests and selected Golden Dossiers. Promotion remains proposal-first and requires a measurable improvement, no privacy/grounding regression, a rollback path, and human approval for medium/high risk.

- [ ] **Step 5: Run tests and commit**

```bash
python3 -m pytest tests/evolution tests/test_domain_autoresearch.py -v
git add src/getinfo/evolution src/getinfo/intelligence/autoresearch_recommender.py src/getinfo/intelligence/autoresearch_patch_execution.py config/technology-radar.yaml tests/evolution
git commit -m "feat: add canary-driven long-term evolution"
```

---

### Task 21: Remove Dead Paths, Restore Production, and Prove Portability

**Files:**
- Create: `scripts/deprecation_inventory.py`
- Create: `scripts/production_acceptance.py`
- Create: `tests/test_production_acceptance.py`
- Modify or delete only after migration: oversized legacy reporting, WebUI, daily-heavy, goal-loop, duplicate acceptance, and obsolete contract paths identified by the inventory.
- Update: `README.md`
- Update: `AGENTS.md`
- Update: `docs/operations/portable-runtime-runbook.md`
- Create: `docs/operations/dossier-production-runbook.md`

**Interfaces:**
- Produces a reviewed deprecation manifest and one final production acceptance receipt.
- Acceptance covers local Mac, Azure VPS, fresh restore target, StudyOS, and sanitized Git state.

- [ ] **Step 1: Build a reference-aware deprecation inventory**

```python
def test_deprecation_inventory_blocks_referenced_files(tmp_repo: Path) -> None:
    inventory = build_deprecation_inventory(tmp_repo)
    assert all(item.action != "delete" for item in inventory.items if item.import_references or item.contract_references)
```

The inventory records imports, CLI references, contracts, systemd units, tests, docs, database consumers, replacement path, migration status, and rollback source.

- [ ] **Step 2: Split or delete legacy monoliths only after parity**

Remove legacy functions when their callers use dossier/harness/API/renderer replacements and their tests pass. Preserve history in Git; do not create archive copies inside the live source tree.

- [ ] **Step 3: Run the complete isolated test matrix**

```bash
python3 -m pytest -q
cd webui && npm run test && npm run build
```

Expected: all tests pass, no test writes outside its temporary runtime, and no test waits on uncontrolled live network access.

- [ ] **Step 4: Restore and soak the VPS**

Deploy from the private Git repository or signed runtime bundle, migrate PostgreSQL, install static frontend, start timers, and run a 24-hour soak. Acceptance requires disk below 70%, zero failed units, responsive `/healthz` and `/app`, successful provider smoke, and no false-success research receipts.

- [ ] **Step 5: Prove fresh-machine portability**

Restore a sanitized bundle to a clean Linux environment with a new database, import one capsule, open the dashboard, render a dossier, and verify hashes. No DigitalOcean/Azure-specific path may be required outside provider configuration.

- [ ] **Step 6: Run privacy and output parity audits**

Verify Git, public outputs, object storage, and VPS contain no unapproved private originals or secrets. Verify Dashboard, HTML, Markdown, and StudyOS views use the same published claim/evidence set.

- [ ] **Step 7: Present the release-candidate checkpoint and commit**

```bash
git add -A
git diff --cached --check
git commit -m "release: complete dossier-first private research OS"
```

Expected: production acceptance artifact, recovery bundle, migration report, deprecation manifest, Golden Dossier evaluations, visual QA evidence, and user release approval.

---

## Continuous Execution Rules

1. Execute tasks in order because later interfaces depend on earlier ones.
2. Use a fresh implementation subagent per task where multi-agent support is available.
3. After each task, run its focused tests and a reviewer gate before committing.
4. Re-run the global fast suite after Tasks 3, 5, 10, 14, 17, and 20.
5. Continue automatically after a passed gate; do not request confirmation for ordinary implementation details.
6. Pause only at the four user checkpoints or a hard blocker listed in Global Constraints.
7. Never weaken an acceptance condition to make a task pass; fix the implementation or record a truthful blocker.
8. Maintain `artifacts/implementation/<task-id>/receipt.json` with tests, files, commit, blockers, and next task.

## Plan Self-Review Checklist

- The implementation covers every section of the approved design: dossier core, loops,
  foresight, research operators, single-model-capable harness, Paper Atlas, multimodal review,
  dashboard, outputs, integrations, storage, cleanup, Golden Dossiers, longevity, and production
  acceptance.
- Function and type names are stable across producer and consumer tasks.
- No task treats path existence, fixture-only output, fallback AI, or synthetic records as
  production success.
- Destructive cleanup remains manifest- and approval-gated.
- The plan contains no undefined implementation placeholder or silent future dependency.
