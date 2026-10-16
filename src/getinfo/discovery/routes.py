from __future__ import annotations

from typing import Literal

from fastapi import HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from getinfo.discovery.investigations import InvestigationRequest, Investigations


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    reviewHash: str = Field(pattern=r"^[a-f0-9]{64}$")


def install_routes(app, store, *, enabled, readable=False):
    jobs = Investigations(store)
    app.state.investigations = jobs
    app.state.discovery_enabled = enabled
    prefix = "/api/v1/workbench"

    def require_enabled():
        if not enabled:
            raise HTTPException(503, "Manual discovery is disabled; no model or fixture fallback")

    def require_readable():
        if not (enabled or readable):
            require_enabled()

    @app.get(prefix + "/investigations/capabilities")
    def capabilities():
        return {"enabled": enabled, "readable": enabled or readable, "runtime": "codex_python_sdk", "model": "gpt-6.1-sol",
                "reasoningEffort": "xhigh", "automaticScheduling": False,
                "maxBusinessCalls": 40, "maxPublicCaptures": 20, "timeoutSeconds": 1200}

    @app.post(prefix + "/investigations", status_code=202)
    def create(payload: InvestigationRequest):
        require_enabled()
        return jobs.enqueue(payload.question, window_days=payload.window_days,
                            previous_run_id=payload.previous_run_id)

    @app.get(prefix + "/investigations/{run_id}")
    def detail(run_id: str):
        require_readable()
        return jobs.result(run_id)

    @app.post(prefix + "/investigations/{run_id}/cancel")
    def cancel(run_id: str):
        require_enabled()
        return jobs.cancel(run_id)

    @app.get(prefix + "/investigations/{run_id}/materials/{version_id}")
    def material(run_id: str, version_id: str, offset: int = Query(default=0, ge=0)):
        require_readable()
        result = jobs.result(run_id)
        if not any(m["documentVersionId"] == version_id for m in result["materials"]):
            raise HTTPException(404, "Source version is not bound to this investigation")
        return jobs.research.read_material(version_id, offset=offset)

    @app.get(prefix + "/investigations/{run_id}/handoff")
    def handoff(run_id: str):
        require_readable()
        return Response(jobs.handoff(run_id), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="getinformation-{run_id}.md"'})

    @app.post(prefix + "/research-proposals/{proposal_id}/decision")
    def decide(proposal_id: str, payload: ReviewRequest):
        require_enabled()
        try:
            return jobs.decide(proposal_id, decision=payload.decision, review_hash=payload.reviewHash)
        except LookupError as exc:
            raise HTTPException(404, "Proposal not found") from exc
        except PermissionError as exc:
            raise HTTPException(403, "Proposal cannot be promoted under the current approval policy") from exc
