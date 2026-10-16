# GetInformation

An independent, local, agent-native research intelligence workbench.

**Observe developments → read exact sources → connect existing knowledge → question
and investigate → preserve evidence-backed drafts and opportunity candidates.**
Codex is a replaceable investigator, not the owner of the Library. Deep learning
and actual GPU/code experiments belong in ChatGPT/Codex and external workspaces.

## Start Here

- [Current verified progress, branch and PR](docs/context/current-progress.md)
- [Lean Core installation, footprint and acceptance](docs/context/lean-core-v0.1.md)
- [Workbench user guide](webui/README.md)
- [Product and engineering knowledge](docs/context/legacy-recovery/architecture-decisions.md)
- [Research reading library](docs/research/README.md) and [people/Lab source atlas](docs/research/source-atlas/README.md)

## Local Product

The existing Figma-derived Stream, Library, Reader and Context provide search,
source/evidence navigation, version-bound highlights/notes, saved reading state
and manual public-HTML intake. SQLite and immutable document objects stay local.
Explicit ResearchTools and reviewable proposals connect investigation results;
source-page changes never directly become canonical facts.

The clean V0.1 bundle runs installed code and built assets outside the source
checkout. Node, old artifacts, VPS services and database servers are not needed
to serve it. Its default is **saved research + safe handoff, no native execution**:

```bash
# Development setup/build, once:
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
npm --prefix webui ci
npm --prefix webui run build

# Choose a fresh destination. --clone-from is optional, explicit, local-only.
.venv/bin/python scripts/install_lean_core.py \
  --destination "$HOME/.local/share/getinformation/lean-v01" \
  --clone-from /path/to/verified-workspace --with-worker

"$HOME/.local/share/getinformation/lean-v01/backend/bin/python" -m getinfo.core serve \
  --root "$HOME/.local/share/getinformation/lean-v01/state" \
  --assets "$HOME/.local/share/getinformation/lean-v01/ui" --port 5181
```

Do not point acceptance at the protected original Workbench. The optional isolated
worker installation does not enable execution. Native scope/history gates remain;
moving directories requires safe handoff, not bypassing those gates. PDF parsing
and image-processing dependencies are opt-in `documents` / `media` extras.

For ordinary developer mode and explicitly approved investigations, the existing
[`scripts/workbench.py`](scripts/workbench.py) remains supported. See the
[Agent-native guide](docs/context/agent-native-discovery-v0.1.md) before enabling
an investigator. A new login/model session is not required to read saved research.

## Code And Validation

| Ownership | Location |
| --- | --- |
| Presentation (Approved Figma unchanged) | `webui/` |
| Workbench and local source intake | `src/getinfo/workbench/` |
| Shared research services, tools and approval | `src/getinfo/application/`, `src/getinfo/ai_tools/` |
| Bounded Codex integration and continuity | `src/getinfo/discovery/` |
| Source versions and frozen read semantics | `src/getinfo/source_documents/`, `src/getinfo/research_slice/` |
| Current implementation context | `docs/context/current-progress.md` |

```bash
.venv/bin/python -m pytest
npm --prefix webui run check
```

SDK regression tests need their separate worker/Agents SDK environments; backend
FastAPI and MCP/SDK dependency sets must not be mixed. A passing deterministic
test is not a live model, publication, monitoring or scientific result.

## Boundaries And History

- No default schedules, broad crawl, autonomous canonical writes or experiments.
  The [Automation Registry](docs/operations/automation-registry.md) records owners;
  retained timer definitions are not enabled-state evidence.
- The Workbench-only API profile excludes old experiment/operations/agent-control
  routers. Explicit legacy tooling and its regression tests remain in Git; this is
  runtime retirement, not a claim that every legacy module can already be deleted.
- Historical [Azure exit](docs/operations/azure-exit-20260909.md),
  [recovery](docs/context/legacy-recovery/README.md) and deployment/contract code
  are reference-only, not the current quick start.
- Unique data still needs [independent recovery proof](docs/operations/runtime-retention.md).
  [Disposable test policy](docs/operations/disposable-test-retention-v0.1.md) was
  approved for one exact batch; [13,051 regenerated test files were removed](docs/operations/disposable-test-execution-v0.1.md).
  Unique historical/private data remains protected; future batches need approval.
- Credentials, auth, raw questions, databases, downloaded bodies, traces and
  private research remain local. Grounded and synthetic fixtures stay separate.
  No automatic main merge, cloud provisioning or paid model fallback.
