# Application Service + AI Tool Foundation

Scope: implement the approved next phase without changing frozen domain/read
contracts, Figma, frontend, production collectors or the Workbench database.

## Execution Ledger

- [x] Validate and checkpoint the portable UI export (commit `b2aff1a`, pushed
  to `codex/workbench-learning-01`). Model-directory tests: 67 passed; strict
  literal TypeScript and packet reference validation passed.
- [x] Typed application operations over the existing offline slice/Dossier store.
- [x] Thin opt-in read API; no implicit fixture/production fallback.
- [x] Allowlisted tool adapter, approval boundary and application audit.
- [x] One SDK-driven deterministic ReAct tool workflow and persisted proposal.
- [x] Regression/type/fixture checks, fresh-context review and delivery guide.
  Final suite: 2684 passed, 40 environment/data skips; six SDK tests passed in
  a clean separate environment; 80 fixture tests, strict actual-response/packet
  TypeScript, 22 relative file links and unchanged Workbench hash verified.

## Rulings

- Continue on the existing user-selected feature branch. Do not fork a new
  checkout or merge to main; the approved workflow explicitly builds on the
  checkpoint in this checkout.
- The SDK spike uses an injected offline model, tracing disabled, no credentials
  or provider requests. This verifies SDK orchestration, not CPA authentication,
  reasoning quality or live tool-call protocol compatibility.
- Collection is a bounded deterministic local capture adapter for explicitly
  configured sources. No new network collector or arbitrary URL/body tool.
- Grounded ReAct has no existing research question. The example must report that
  absence and create a pending proposal, not reuse fictional questions.
- Approvals originate from a trusted host authority, bound to exact proposal
  content, operation and full review payload. No approval/identity/destructive
  capability is exposed to the agent.
- Existing Dossier events store proposals and audits; existing analysis_artifacts
  stores draft versioned analysis. No migration or parallel truth store.

## Verification

Write failing tests first, then implement each boundary. Check unchanged
Workbench/frozen-contract hashes; retain run receipts under ignored artifacts.
Report deterministic SDK verification separately from live-provider verification.
