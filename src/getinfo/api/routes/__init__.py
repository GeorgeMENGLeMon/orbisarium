from __future__ import annotations

from fastapi import FastAPI

def register_routes(app: FastAPI, *, profile="legacy") -> None:
    from getinfo.api.routes import profiles, sources

    if profile == "workbench":
        routers = (sources.router, profiles.router)
    elif profile == "legacy":
        from getinfo.api.routes import (
            agents, dossiers, experiments, foresight, graph, multimodal_review,
            operations, outputs, overview, paper_atlas, research_runs,
        )
        routers = (overview.router, sources.router, profiles.router, dossiers.router,
                   research_runs.router, graph.router, paper_atlas.router,
                   multimodal_review.router, experiments.router, foresight.router,
                   outputs.router, agents.router, operations.router)
    else:
        raise ValueError("Unknown API profile")
    for router in routers:
        app.include_router(router, prefix="/api/v1")
