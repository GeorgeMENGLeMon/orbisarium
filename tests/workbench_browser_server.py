"""Isolated browser-test server; fixture transport never contacts the network."""

import sys
import tempfile
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import uvicorn

from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.application.research import ResearchApplication


def article(url, title):
    body = "\n\n".join(
        f"Section {i}. This is synthetic browser-test evidence, not a published research result. "
        * 4
        for i in range(25)
    )
    return Article(url, title, body, body.encode(), "text/plain", source_label="Fixture Lab")


with tempfile.TemporaryDirectory(prefix="getinfo-browser-") as directory:
    research_root = Path(directory) / "research"
    packet = json.loads((Path(__file__).resolve().parents[1] / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json").read_text())
    for dataset in ("grounded", "synthetic"):
        prepared = ResearchApplication.prepare_export(research_root / dataset, packet, dataset)
        prepared.close()
    app = create_workbench_app(Path(directory) / "workbench", research_services={
        dataset: (lambda d=dataset: ResearchApplication.connect(research_root / d, d))
        for dataset in ("grounded", "synthetic")
    })
    for i in range(3):
        app.state.workbench.save_article(
            article(f"https://example.com/test-{i}", f"测试资料 {i + 1}: Research reading fixture"),
            entities=[{"id": f"fixture-lab-{i}", "name": f"Fixture Lab {i + 1}", "kind": "organization"}],
        )
    app.state.workbench.import_library(records=[
        {"id": "fixture-researcher", "name": "Fixture Researcher", "kind": "researcher",
         "identity_url": "https://example.com/person", "topics": ["AI infra", "Sequence models"],
         "status": "candidate", "why": "Synthetic profile for browser tests.",
         "channels": {"research": "https://example.com/research", "x": None},
         "open_questions": "Affiliation not verified.",
         "artifact": {"title": "Fixture method", "url": "https://example.com/test-0", "type": "technical article", "review": "Synthetic reading note. " * 50},
         "more": ["https://example.com/external-paper"]},
        {"id": "fixture-institute", "name": "Fixture Institute", "kind": "lab",
         "identity_url": "https://example.com/institute", "topics": ["AI infra"]},
        {"id": "fixture-seminar", "name": "Fixture Seminar", "kind": "seminar",
         "identity_url": None, "topics": []},
    ] + [{"id": f"directory-fixture-{i}", "name": f"Z Directory Fixture {i:03}", "kind": "researcher", "topics": []} for i in range(110)])

    def capture(url):
        if "blocked" in url:
            raise ValueError("login_wall_page")
        return article(url, "测试导入: Public article fixture")

    def refresh(source):
        if source["id"] == "src_anthropic_research":
            raise ValueError("fixture_source_failure")
        return [article(source["url"] + "test", "测试来源更新: " + source["name"])]

    app.state.runner.importer = capture
    app.state.runner.refresh = refresh
    uvicorn.run(app, host="127.0.0.1", port=8189, access_log=False)
