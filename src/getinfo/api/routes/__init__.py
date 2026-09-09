from __future__ import annotations

from fastapi import FastAPI

from getinfo.api.routes import (
    agents,
    dossiers,
    experiments,
    foresight,
    graph,
    multimodal_review,
    operations,
    outputs,
    overview,
    paper_atlas,
    profiles,
    research_runs,
    sources,
)


def register_routes(app: FastAPI) -> None:
    for router in (
        overview.router,
        sources.router,
        profiles.router,
        dossiers.router,
        research_runs.router,
        graph.router,
        paper_atlas.router,
        multimodal_review.router,
        experiments.router,
        foresight.router,
        outputs.router,
        agents.router,
        operations.router,
    ):
        app.include_router(router, prefix="/api/v1")
