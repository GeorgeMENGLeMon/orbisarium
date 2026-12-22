"""FastAPI routes for Collector V2, Clean 4-Layer Overlay Store, and Local Private Clipper."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from getinfo.collector_v2.adapters import HttpFetcher
from getinfo.collector_v2.clipper import ingest_local_clip
from getinfo.collector_v2.contracts import (
    ClipIngestReceipt,
    ClipIngestRequest,
    InteractionV2Receipt,
    InteractionV2Request,
    PassageAnchorV2Request,
    RefreshReceiptV2,
    RefreshV2Request,
    SourcesV2Response,
)
from getinfo.collector_v2 import geo_routes
from getinfo.collector_v2.schema import SCHEMA_VERSION
from getinfo.collector_v2.service import CollectorV2Service
from getinfo.collector_v2.store import CollectorV2Store, VersionConflictError


def install_collector_v2_routes(
    app: FastAPI,
    overlay_root: Path,
    *,
    prefix: str = "/api/v1/workbench/reading-stream",
    fetcher: HttpFetcher | None = None,
) -> CollectorV2Service:
    """Install Collector V2 + `/api/ingest/clip` endpoints backed exclusively by `overlay_root`."""
    store = CollectorV2Store(overlay_root)
    store.seed_default_sources()
    service = CollectorV2Service(store, fetcher=fetcher)
    app.state.collector_v2_store = store
    app.state.collector_v2_service = service
    geo_routes.install(app, store, prefix)

    @app.get(prefix + "/sources/v2", response_model=SourcesV2Response)
    def get_sources_v2(kind: str | None = Query(default=None)):
        channels = store.list_channels(kind=kind)
        counts = {
            "total": len(channels),
            "verified": sum(1 for c in channels if c["channelStatus"] == "verified"),
            "unverified": sum(1 for c in channels if c["channelStatus"] == "unverified"),
            "blocked": sum(1 for c in channels if c["channelStatus"] == "blocked"),
        }
        return {"schemaVersion": SCHEMA_VERSION, "channels": channels, "counts": counts}

    @app.post(prefix + "/sources/v2/refresh", response_model=RefreshReceiptV2)
    def post_sources_v2_refresh(payload: RefreshV2Request):
        return service.refresh_channels(
            channel_ids=payload.channelIds,
            kinds=list(payload.kinds) if payload.kinds else None,
            max_per_channel=payload.maxPerChannel,
        )

    def _handle_clip(payload: ClipIngestRequest) -> dict[str, Any]:
        return ingest_local_clip(
            store,
            url=str(payload.url),
            title=payload.title,
            body=payload.body,
            platform=payload.platform,
            author=payload.author,
            tags=payload.tags,
        )

    @app.post("/api/ingest/clip", response_model=ClipIngestReceipt)
    def post_ingest_clip_root(payload: ClipIngestRequest):
        return _handle_clip(payload)

    @app.post(prefix + "/ingest/clip", response_model=ClipIngestReceipt)
    def post_ingest_clip_workbench(payload: ClipIngestRequest):
        return _handle_clip(payload)

    @app.get(prefix + "/v2/documents")
    def get_v2_documents(
        q: str | None = Query(default=None),
        include_private: bool = Query(default=True),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        return service.list_documents_with_meta(query=q, include_private=include_private, limit=limit)

    @app.post(prefix + "/v2/documents/{document_id}/anchors")
    def post_v2_anchor(document_id: str, payload: PassageAnchorV2Request):
        try:
            return store.create_passage_anchor(
                document_id=document_id,
                version_id=payload.versionId,
                content_sha256=payload.contentSha256,
                block_id=payload.blockId,
                start_utf16=payload.startUtf16,
                end_utf16=payload.endUtf16,
                quote_text=payload.quoteText,
                note=payload.note,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post(prefix + "/v2/interactions", response_model=InteractionV2Receipt)
    def post_v2_interaction(payload: InteractionV2Request):
        return store.record_interaction(
            action=payload.action,
            document_id=payload.documentId,
            version_id=payload.versionId,
            entity_id=payload.entityId,
            snapshot_id=payload.snapshotId,
            context=payload.context,
        )

    @app.get(prefix + "/v2/interactions")
    def get_v2_interactions():
        return store.list_interactions_summary()

    @app.get(prefix + "/v2/proposals")
    def get_v2_proposals(status: str | None = Query(default=None)):
        return {"proposals": store.list_proposals(status=status)}

    return service
