"""Isolated, loopback-only preview. No Workbench initialization or write routes."""
from contextlib import contextmanager
from pathlib import Path
import argparse
import re
import sqlite3
import sys

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from getinfo.api.dependencies import BackendUnavailable, ResourceNotFound
from getinfo.api.routes.research import router as research_router
from getinfo.application.research import ResearchApplication
from getinfo.research_slice.journal import Journal
from getinfo.research_slice.service import SliceService
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.utils import utc_now
from getinfo.workbench.store import WorkbenchStore

DAILY = ROOT / "output/local-workpad/user-workspace"
PREPARED = ROOT / "artifacts/runs/2026-10-09/library-integration-v01/research/grounded"


@contextmanager
def read_db(path):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        yield conn
    finally:
        conn.close()


class ReadOnlyWorkbench(WorkbenchStore):
    def __init__(self):
        self.root = DAILY
        self.db = DAILY / "data/runtime.sqlite"
        self.objects = DAILY / "data/source-objects"

    def connection(self):
        return read_db(self.db)


store = ReadOnlyWorkbench()


@contextmanager
def research(path, objects, fixed_date):
    with read_db(path) as conn:
        journal = Journal(conn, "grounded", utc_now)
        as_of = journal.get("export_metadata", "metadata")["projectionAsOf"] if fixed_date else utc_now()
        repo = SourceDocumentRepository(conn, object_root=objects, dialect="sqlite")
        yield ResearchApplication(SliceService(journal, repo), as_of=as_of)


def research_app(factory):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.research_services = {"grounded": factory}
    app.include_router(research_router, prefix="/api/v1")
    app.add_exception_handler(ResourceNotFound, lambda _, error: JSONResponse({"error": {"message": str(error)}}, 404))
    app.add_exception_handler(BackendUnavailable, lambda _, error: JSONResponse({"error": {"message": str(error)}}, 503))
    return app


app = research_app(lambda: research(PREPARED / "data/slice.sqlite", PREPARED / "objects", True))
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
local_app = research_app(lambda: research(store.db, store.objects, False))
app.mount("/local", local_app)


def public_items():
    with store.connection() as conn:
        return {r["id"]: r["document_id"] for r in conn.execute(
            "SELECT i.id, i.document_id FROM wb_items i JOIN source_document_versions_v2 v "
            "ON v.id=i.version_id AND v.document_id=i.document_id WHERE v.privacy_scope='public'"
        )}


@local_app.middleware("http")
async def public_document_neighborhoods(request, next_handler):
    match = re.fullmatch(r"/local/api/v1/research/grounded/entities/([^/]+)/(snapshot|neighborhood)", request.url.path)
    if not match or match.group(1) not in public_items().values():
        return JSONResponse({"error": {"message": "No public local article"}}, 404)
    return await next_handler(request)


@app.middleware("http")
async def preview_content_policy(request, next_handler):
    response = await next_handler(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


@app.get("/api/v1/workbench/timeline")
def timeline():
    allowed = public_items()
    data = store.timeline()
    data["items"] = [item for item in data["items"] if item["id"] in allowed]
    data["total"] = len(data["items"])
    data["entities"] = []
    for item in data["items"]:
        item.pop("analysis", None)
    return data


@app.get("/api/v1/workbench/events/{event_id}")
def reader(event_id: str):
    if event_id not in public_items():
        raise HTTPException(404, "No public local article")
    item = store.reader(event_id)
    item["analysis"] = None
    return item


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5206)
    parser.add_argument("--dist", type=Path, default=HERE / "dist")
    args = parser.parse_args()
    app.mount("/", StaticFiles(directory=args.dist.resolve(), html=True))
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
else:
    app.mount("/", StaticFiles(directory=HERE / "dist", html=True))
