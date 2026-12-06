"""Zero-friction launcher (`orbi-run`) for the real Orbisarium Reading Stream Workbench.

Serves the authentic compiled React Reading Stream UI (`reading-stream.html`)
backed by a portable cross-platform FastAPI + SQLite runtime:
- Works 100% out-of-the-box with zero API key and zero Node.js required.
- Automatically enables Ion OpenAI conversation, source-grounded Q&A,
  cross-source synthesis, and assisted search via OpenAI Agents API
  (`POST /v1/agents/sessions`, `OpenAI-Beta: agents=v1`) when `.env.local`
  or `OPENAI_API_KEY` is configured.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import socket
import threading
import time
import urllib.request
import webbrowser

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt

from getinfo.workbench.agent_runtime import (
    AuthorizedSource,
    InvestigationService,
    OpenAIAgentsApiRuntime,
    load_local_agent_config,
)
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.demo_reading_stream import install_portable_reading_stream
from getinfo.workbench.ingest import Article
from getinfo.workbench.investigation_routes import install_investigation_routes
from getinfo.workbench.reading_stream import section_views, split_source_sections


DEMO_WEBUI_DIR = Path(__file__).resolve().with_name("demo_webui")
APP_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = APP_ROOT.parent

REVISION_PREFIX = (
    "【来源修订说明 V2】出版方在原文顶部补充了测试口径备注，导致下方段落行号发生顺移。"
    "旧版本 V1 的批注与阅读位置不会静默漂移到本版正文。\n\n"
)


def parse_reader_blocks(markdown: str) -> list[dict[str, str]]:
    """Parse Markdown blocks using the exact same line-id convention as WorkbenchStore.annotation_blocks."""
    blocks: list[dict[str, str]] = []
    tokens = MarkdownIt().parse(markdown or "")
    for index, token in enumerate(tokens[:-1]):
        if token.type not in {"paragraph_open", "heading_open"} or not token.map:
            continue
        inline = tokens[index + 1]
        if inline.type != "inline":
            continue
        text = "".join(
            child.content for child in inline.children or []
            if child.type in {"text", "code_inline"}
        )
        blocks.append({
            "blockId": f"line:{token.map[0] + 1}",
            "kind": "heading" if token.type == "heading_open" else "paragraph",
            "text": text,
        })
    return blocks


def _resolve_env_file(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    for candidate in (APP_ROOT / ".env.local", WORKSPACE_ROOT / ".env.local", Path.cwd() / ".env.local"):
        if candidate.is_file():
            return candidate
    return None


def _find_available_port(preferred: int, span: int = 20) -> int:
    for port in range(preferred, min(preferred + span, 65535)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"No free local port available in range {preferred}-{preferred + span - 1}")


def _open_browser_when_ready(url: str, status_url: str) -> None:
    def worker() -> None:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(status_url, timeout=1.0) as resp:
                    if resp.status == 200:
                        webbrowser.open(url)
                        return
            except Exception:
                time.sleep(0.2)
    threading.Thread(target=worker, daemon=True).start()


def create_demo_app(
    state_root: Path,
    *,
    env_path: Path | None = None,
    proxy_url: str | None = None,
    external_runtime: OpenAIAgentsApiRuntime | None = None,
):
    state_root = Path(state_root).expanduser().resolve()
    app = create_workbench_app(state_root, start_worker=False)
    store = app.state.workbench

    if external_runtime is None:
        resolved_env = _resolve_env_file(env_path)
        cfg = load_local_agent_config(resolved_env)
        effective_proxy = proxy_url or cfg["proxy_url"]
        if cfg["api_key"]:
            external_runtime = OpenAIAgentsApiRuntime(
                api_key=cfg["api_key"],
                agent_id=cfg["agent_id"],
                proxy_url=effective_proxy,
            )

    # Mount the full real Reading Stream backend (seeded with the 5 public
    # sources + Report + Idea + Library + Ion Agents API tools).
    stream = install_portable_reading_stream(app, store, external_runtime=external_runtime)
    app.state.reading_stream = stream

    # Also mount the programmatic InvestigationService routes & SQLite audit log.
    service = InvestigationService(store.db, external_runtime=external_runtime)
    app.state.investigation_service = service

    def resolve_source(item_id: str, version_id: str) -> AuthorizedSource:
        if item_id.startswith("editorial-") and item_id in stream.by_id:
            item = stream.by_id[item_id]
            if item["versionId"] != version_id:
                raise ValueError(
                    f"Version mismatch for {item_id}: requested {version_id}, current {item['versionId']}"
                )
            return AuthorizedSource(
                item_id=item["id"],
                version_id=item["versionId"],
                title=item["title"],
                publisher=item["publisher"],
                url=item.get("url"),
                sections=item["sections"],
            )
        reader = store.reader(item_id)
        if reader["versionId"] != version_id:
            raise ValueError(
                f"Version mismatch for {item_id}: requested {version_id}, current {reader['versionId']}"
            )
        sections = section_views(split_source_sections(reader["body"] or ""))
        return AuthorizedSource(
            item_id=reader["id"],
            version_id=reader["versionId"],
            title=reader["title"],
            publisher=reader.get("sourceLabel") or reader.get("author") or "Source",
            url=reader.get("sourceUrl"),
            sections=sections,
        )

    install_investigation_routes(app, service, resolve_source)

    @app.get("/api/v1/workbench/demo/events/{event_id}/blocks")
    def event_blocks(event_id: str):
        reader = store.reader(event_id)
        body = reader["body"] or ""
        return {
            "eventId": reader["id"],
            "versionId": reader["versionId"],
            "bodyHash": reader["bodyHash"],
            "revised": body.startswith("【来源修订说明 V2】"),
            "blocks": parse_reader_blocks(body),
        }

    @app.post("/api/v1/workbench/demo/events/{event_id}/simulate-revision")
    def simulate_revision(event_id: str):
        """Create a genuine V2 revision via WorkbenchStore to demonstrate stale annotations & 409 guard."""
        current = store.reader(event_id)
        prev_version = current["versionId"]
        body = current["body"] or ""
        if body.startswith("【来源修订说明 V2】"):
            raise HTTPException(409, "当前演示条目已处于修订版 V2，可直接测试旧版位置写入拦截（409）。")
        new_body = REVISION_PREFIX + body
        store.save_article(
            Article(
                url=current["sourceUrl"],
                title=current["title"],
                body=new_body,
                payload=new_body.encode("utf-8"),
                content_type="text/markdown",
                author=current.get("author"),
                published_at=current.get("publishedAt"),
                source_label=current.get("sourceLabel"),
            ),
            origin="demo_revision_v2",
        )
        updated = store.reader(event_id)
        annots = store.annotations(event_id)
        return {
            "eventId": event_id,
            "previousVersionId": prev_version,
            "currentVersionId": updated["versionId"],
            "bodyHash": updated["bodyHash"],
            "activeAnnotations": len(annots["active"]),
            "staleAnnotations": annots["staleCount"],
        }

    @app.get("/api/v1/workbench/demo/graph")
    def demo_local_graph():
        """Expose the Reading Stream Local Graph plus live saved investigation drafts."""
        nodes = [dict(n) for n in stream.graph["nodes"]]
        edges = [dict(e) for e in stream.graph["edges"]]
        for run in service.list_runs(limit=6):
            run_id = run["id"]
            short_q = run["question"][:22] + ("…" if len(run["question"]) > 22 else "")
            nodes.append({
                "id": run_id,
                "kind": "draft",
                "label": f"研究笺草稿：{short_q}",
                "sublabel": f"{'Agents API' if run['modelUsed'] else '本地摘录'} · 验真 {run['citationSummary']['verifiedLocal']} 条",
                "modelUsed": run["modelUsed"],
            })
            linked: set[str] = set()
            for cite in run.get("citations", []):
                target = cite.get("itemId")
                if cite.get("verification") == "verified_local" and target and target not in linked:
                    linked.add(target)
                    edges.append({
                        "source": run_id,
                        "target": target,
                        "kind": "verified_citation",
                        "label": "已核验引文回跳",
                    })
        return {"nodes": nodes, "edges": edges}

    @app.get("/", include_in_schema=False)
    def index():
        html_path = DEMO_WEBUI_DIR / "reading-stream.html"
        if not html_path.is_file():
            raise HTTPException(503, "Compiled Reading Stream frontend is missing; rebuild demo_webui first.")
        return FileResponse(html_path)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    assets_dir = DEMO_WEBUI_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="reading-stream-assets")

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="orbi-run",
        description="一键启动 Orbisarium 真实阅读台（Reading Stream UIX）与受控 OpenAI Agents API。",
    )
    parser.add_argument("--port", type=int, default=5260, help="首选本地端口（被占用时自动递增）")
    parser.add_argument(
        "--state",
        type=Path,
        default=APP_ROOT / ".runtime/orbisarium-reading-stream",
        help="本地 SQLite 与原文状态目录",
    )
    parser.add_argument("--env-file", type=Path, default=None, help="可选 .env.local 路径")
    parser.add_argument("--proxy", type=str, default=None, help="可选 HTTPS 代理地址，如 http://127.0.0.1:7892")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--check", action="store_true", help="仅运行无阻塞自检并退出")
    args = parser.parse_args(argv)

    if not 1024 <= args.port <= 65535:
        parser.error("请选择 1024–65535 之间的本地非特权端口")

    app = create_demo_app(args.state, env_path=args.env_file, proxy_url=args.proxy)
    st = app.state.investigation_service.status()

    if args.check:
        from fastapi.testclient import TestClient
        with TestClient(app, base_url="http://127.0.0.1") as client:
            home = client.get("/")
            assert home.status_code == 200 and "reading-stream" in home.text
            stream_data = client.get("/api/v1/workbench/reading-stream").json()
            library_data = client.get("/api/v1/workbench/reading-stream/library").json()
            status = client.get("/api/v1/workbench/agent-investigations/status").json()
        print(
            f"OK | ui=reading-stream | items={len(stream_data['items'])} | "
            f"graphNodes={len(stream_data['graph']['nodes'])} | "
            f"libraryCandidates={len(library_data['candidates'])} | "
            f"assistedSearch={stream_data['assistedSearchProvider']} | "
            f"agentId={status['agentId']}"
        )
        return 0

    port = _find_available_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    mode_label = (
        f"OpenAI Agents API 已就绪（agent_id={st['agentId'] or 'inline'}，在右侧 Ion 面板点「开启 OpenAI 对话」触发）"
        if st["externalAvailable"]
        else "离线本地模式（未配置 API Key，可直接阅读、标星、批注、看关系图、整理资料笺与本地检索）"
    )
    print("=" * 68)
    print("  Orbisarium 阅读台（Reading Stream）已启动")
    print(f"  访问地址：{url}")
    print(f"  运行模式：{mode_label}")
    print(f"  数据目录：{args.state.expanduser().resolve()}")
    print("  停止方式：在此窗口按 Ctrl+C")
    print("=" * 68, flush=True)

    if not args.no_browser:
        _open_browser_when_ready(url, f"http://127.0.0.1:{port}/api/v1/workbench/reading-stream")

    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
