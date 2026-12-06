# Golden Dossier Benchmark

The Golden Dossier benchmark is the final hard gate for a persisted research run. The
evaluator itself does not collect, synthesize, or invent missing work. Live acceptance is
available only through the runtime finalizer, which rebuilds receipts from the same run's
database rows, signed execution traces, immutable dossier snapshot, measured experiments,
and rendered output bytes.

## Fixture And Live Runs

Fixture mode is a deterministic conformance check using a local fixture declared with
`"mode": "fixture"` and `"manifest_origin": "fixture"`. A fixture result is always
`fixture_pass`, never a live acceptance or promotion.

```bash
python3 scripts/run_golden_dossier.py \
  --case kernel_design_autoresearch \
  --mode fixture \
  --output artifacts/golden-dossiers
```

Live mode requires the exact `run_id` that produced the investigation, model stages,
analysis, research actions, and experiments. It calls `finalize_golden_dossier_run` before
evaluation. The finalizer may package and verify work, but it cannot manufacture an absent
analysis stage, review, paper node, action, or experiment.

```bash
python3 scripts/run_golden_dossier.py \
  --case kernel_design_autoresearch \
  --mode live \
  --state-db /secure/runtime/run.sqlite \
  --run-id EXISTING_PIPELINE_RUN_ID \
  --dossier-id dossier_live \
  --output artifacts/golden-dossiers
```

For the AutoResearch case, the production-oriented contract owns the full same-run path:

```bash
python3 scripts/run_contract.py \
  --contract contracts/golden-autoresearch-dossier.yaml \
  --run-id autoresearch-YYYYMMDD
```

The contract synchronizes `topic_agent_runtime` into a dossier before investigation so
exploration receipts bind to the correct dossier and to the declared Golden case. It
synchronizes again after analysis and experiments, derives paper-lineage evidence against a
new immutable dossier snapshot, and then invokes the Golden finalizer. A dossier already bound
to one Golden case cannot be rebound to another case.

To inspect an already-produced manifest directly:

```bash
python3 scripts/evaluate_golden_dossier.py \
  --case kernel_design_autoresearch \
  --manifest artifacts/golden-dossiers/kernel_design_autoresearch/RUN/manifest.json \
  --output artifacts/golden-dossiers/kernel_design_autoresearch/RUN/evaluation.json
```

Direct manifest evaluation is a conformance/debugging tool. It cannot grant live acceptance,
even if the supplied JSON resembles a live manifest.

## Artifacts And Gates

Each run writes deterministic JSON payloads in
`<output>/<case>/<timestamp-or-run-id>/manifest.json` and `evaluation.json`. The receipts
contain case, status, hard-gate blockers, and live-acceptance state; they do not expose
database URLs, secrets, or source bodies.

The evaluator requires grounded evidence, full documents, question depth, positive evidence
gain, falsifiable hypotheses, evidence-backed expert operators, measured experiments,
paper-atlas resolution, model-stage receipts, output parity, formal/visual review gates, and
the configured case thresholds. Paper-atlas nodes count as resolved only when the publication
row, canonical URL, source document, document chunk, dossier evidence, frozen snapshot, and
same-run analysis node agree.

The v4 evaluator also validates paper-lineage edges. An edge is resolved only when both endpoint
publications resolve, its relation type is explicit, and every edge evidence ID belongs to the
same frozen dossier snapshot. Paper-centered Golden cases require at least two resolved paper
nodes and one resolved lineage edge by default. Non-paper cases must override those thresholds
explicitly rather than receiving an implicit exemption.

Accepted analysis artifacts are immutable. Topic synchronization writes a
`dossier_evidence_reconciliation` row to `analysis_artifact_derivations` instead of rewriting
the accepted artifact. The derivation records the source artifact hash, derived artifact hash,
dossier snapshot ID and hash, and reconciliation receipt. The finalizer accepts the derivation
only when all hashes and the current snapshot binding verify; a forged, stale, or modified
derivation fails closed with a `paper_lineage_derivation_unverified` blocker.

Formal review receipts are emitted only from the dossier topic's accepted same-run analysis
artifact and its persisted `skeptical_qa_agent` and `synthesis_forecast_agent` rounds. Both
rounds must contain a real provider receipt, a passing semantic critic result, a score of at
least `0.70`, no blockers, and evidence IDs contained in the frozen dossier snapshot. A model
fallback or a shallow/missing review remains blocked.

Visual review starts only after two formal review receipts exist. The runtime opens the
rendered HTML in headless Chrome, captures a 1200x1600 PNG, verifies cross-view semantic hashes,
checks the embedded semantic projection, validates the viewport, and performs a nonblank pixel
variance check. The screenshot and its hash are persisted as a run artifact. Missing Chrome,
failed capture, invalid dimensions, or a blank image cannot produce a visual pass receipt.

`pass` means live acceptance. `fixture_pass` means fixture conformance only. `blocked` or
`blocked_quality_gate` is a truthful result describing what remains; it is never success.
