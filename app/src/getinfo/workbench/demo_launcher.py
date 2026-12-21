"""Zero-friction launcher (`orbi-run`) for the Orbisarium Reading Stream Workbench.

Default mode (Personal Workspace):
- When `~/.local/share/getinformation/lean-v01/state/data/runtime.sqlite` exists
  (or `--workspace <path>` is passed), mounts the personal archive strictly
  read-only (`mode=ro`) and persists all interactive reading state, UTF-16
  highlights, Source-Atlas follows, manual RSS refreshes, and Ion audit logs in
  a separate writable overlay (`~/.local/share/orbisarium/overlay` by default).
- Items marked `privacy_scope="private"` stay 100% readable/searchable offline
  and are hard-blocked (HTTP 403) from outbound paid model calls.

Demo mode (`--demo`, or automatic fallback on a fresh machine without local archive):
- Serves the isolated 7-item portable Reading Stream edition backed by a local
  SQLite store under `app/.runtime/orbisarium-reading-stream`.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import socket
import tempfile
import threading
import time
from typing import Any, Callable
import urllib.request
import webbrowser

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt

from getinfo.collector_v2.adapters import HttpFetcher
from getinfo.collector_v2.routes import install_collector_v2_routes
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
from getinfo.workbench.workspace_reading_stream import (
    DEFAULT_PERSONAL_OVERLAY_ROOT,
    DEFAULT_PERSONAL_SOURCE_ROOT,
    assert_safe_overlay_root,
    install_workspace_reading_stream,
)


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


def _resolve_external_runtime(
    env_path: Path | None,
    proxy_url: str | None,
    external_runtime: OpenAIAgentsApiRuntime | None,
) -> OpenAIAgentsApiRuntime | None:
    if external_runtime is not None:
        return external_runtime
    resolved_env = _resolve_env_file(env_path)
    cfg = load_local_agent_config(resolved_env)
    effective_proxy = proxy_url or cfg["proxy_url"]
    if cfg["api_key"]:
        return OpenAIAgentsApiRuntime(
            api_key=cfg["api_key"],
            agent_id=cfg["agent_id"],
            proxy_url=effective_proxy,
        )
    return None


def _mount_static_ui(app) -> None:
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


def _find_available_port(preferred: int, span: int = 20) -> int:
    for port in range(preferred, min(preferred + span, 65536)):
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


def create_workspace_app(
    source_root: Path,
    overlay_root: Path,
    *,
    env_path: Path | None = None,
    proxy_url: str | None = None,
    external_runtime: OpenAIAgentsApiRuntime | None = None,
    atlas_dir: Path | None = None,
    feed_fetcher: Callable[[str], bytes] | None = None,
    preset_discoverer: Callable[[dict[str, Any], Any], list[dict[str, Any]]] | None = None,
    article_fetcher: Callable[..., Article] | None = None,
    collector_v2_fetcher: HttpFetcher | None = None,
):
    """Create the personal-workspace Reading Stream app (read-only D1 source + writable D2 overlay)."""
    source_root = Path(source_root).expanduser().resolve()
    overlay_root = Path(overlay_root).expanduser().resolve()
    assert_safe_overlay_root(overlay_root, source_root)

    app = create_workbench_app(overlay_root, start_worker=False)
    external_runtime = _resolve_external_runtime(env_path, proxy_url, external_runtime)

    stream = install_workspace_reading_stream(
        app,
        source_root,
        overlay_root,
        atlas_dir=atlas_dir,
        external_runtime=external_runtime,
        feed_fetcher=feed_fetcher,
        preset_discoverer=preset_discoverer,
        article_fetcher=article_fetcher,
    )
    service = InvestigationService(stream.store.db, external_runtime=external_runtime)
    app.state.investigation_service = service

    def resolve_source(item_id: str, version_id: str) -> AuthorizedSource:
        item = stream.by_id.get(item_id)
        if item is None:
            raise ValueError(f"Unknown workspace item: {item_id}")
        if item["versionId"] != version_id:
            raise ValueError(
                f"Version mismatch for {item_id}: requested {version_id}, current {item['versionId']}"
            )
        if item.get("privacyScope") == "private":
            raise PermissionError(
                f"Item {item_id} has privacy_scope=private and cannot be dispatched to external investigations"
            )
        return AuthorizedSource(
            item_id=item["id"],
            version_id=item["versionId"],
            title=item["title"],
            publisher=item["publisher"],
            url=item.get("url"),
            sections=item["sections"],
        )

    install_investigation_routes(app, service, resolve_source)
    install_collector_v2_routes(app, overlay_root, fetcher=collector_v2_fetcher)
    _mount_static_ui(app)
    return app


def create_demo_app(
    state_root: Path,
    *,
    env_path: Path | None = None,
    proxy_url: str | None = None,
    external_runtime: OpenAIAgentsApiRuntime | None = None,
    collector_v2_fetcher: HttpFetcher | None = None,
):
    state_root = Path(state_root).expanduser().resolve()
    app = create_workbench_app(state_root, start_worker=False)
    store = app.state.workbench

    external_runtime = _resolve_external_runtime(env_path, proxy_url, external_runtime)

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
    install_collector_v2_routes(app, state_root, fetcher=collector_v2_fetcher)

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

    _mount_static_ui(app)
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="orbi-run",
        description="一键启动 Orbisarium 个人研究阅读台（默认挂载真实个人工作库只读投影，支持 --demo 切换 7 篇演示）。",
    )
    parser.add_argument("--port", type=int, default=5260, help="首选本地端口（被占用时自动递增）")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="切回 7 篇隔离样例演示模式（不读取个人资料库）",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=None,
        help=f"只读个人工作库目录（默认自动检测 {DEFAULT_PERSONAL_SOURCE_ROOT}）",
    )
    parser.add_argument(
        "--overlay",
        type=Path,
        default=None,
        help=f"可写旁路状态目录（默认 {DEFAULT_PERSONAL_OVERLAY_ROOT}）",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=APP_ROOT / ".runtime/orbisarium-reading-stream",
        help="仅用于 --demo 模式的隔离 SQLite 目录",
    )
    parser.add_argument("--env-file", type=Path, default=None, help="可选 .env.local 路径")
    parser.add_argument("--proxy", type=str, default=None, help="可选 HTTPS 代理地址，如 http://127.0.0.1:7892")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--check", action="store_true", help="仅运行无阻塞自检并退出")
    args = parser.parse_args(argv)

    if not 1024 <= args.port <= 65535:
        parser.error("请选择 1024–65535 之间的本地非特权端口")

    use_demo = args.demo
    source_root: Path | None = None
    if not use_demo:
        candidate = (args.workspace or DEFAULT_PERSONAL_SOURCE_ROOT).expanduser().resolve()
        if (candidate / "data/runtime.sqlite").is_file():
            source_root = candidate
        elif args.workspace is not None:
            parser.error(f"指定的个人工作库缺少 data/runtime.sqlite：{candidate}")
        else:
            use_demo = True

    temp_overlay: tempfile.TemporaryDirectory[str] | None = None
    try:
        if use_demo:
            app = create_demo_app(args.state, env_path=args.env_file, proxy_url=args.proxy)
            mode_tag = "demo"
            overlay_display = str(args.state.expanduser().resolve())
        else:
            assert source_root is not None
            if args.check and args.overlay is None:
                temp_overlay = tempfile.TemporaryDirectory(prefix="orbisarium-check-overlay-")
                overlay_root = Path(temp_overlay.name)
            else:
                overlay_root = (args.overlay or DEFAULT_PERSONAL_OVERLAY_ROOT).expanduser().resolve()
            app = create_workspace_app(
                source_root,
                overlay_root,
                env_path=args.env_file,
                proxy_url=args.proxy,
            )
            mode_tag = "workspace"
            overlay_display = str(overlay_root)

        st = app.state.investigation_service.status()

        if args.check:
            from fastapi.testclient import TestClient

            with TestClient(app, base_url="http://127.0.0.1") as client:
                home = client.get("/")
                assert home.status_code == 200 and "reading-stream" in home.text
                stream_data = client.get("/api/v1/workbench/reading-stream").json()
                library_data = client.get("/api/v1/workbench/reading-stream/library").json()
                graph_data = client.get("/api/v1/workbench/reading-stream/entity-graph").json()
                status = client.get("/api/v1/workbench/agent-investigations/status").json()
            ws_info = stream_data.get("workspace")
            extra = (
                f" | public={ws_info['publicItems']} | private={ws_info['privateItems']}"
                f" | atlas={ws_info['sourceAtlasCount']}+{ws_info['sourceAtlasNotesCount']}notes"
                if ws_info
                else ""
            )
            print(
                f"OK | mode={mode_tag} | ui=reading-stream | items={len(stream_data['items'])}{extra} | "
                f"graphNodes={len(graph_data['nodes'])} | "
                f"libraryProfiles={len(library_data['profiles'])} | "
                f"libraryCandidates={len(library_data['candidates'])} | "
                f"assistedSearch={stream_data['assistedSearchProvider']} | "
                f"agentId={status['agentId']}"
            )
            return 0

        port = _find_available_port(args.port)
        url = f"http://127.0.0.1:{port}/"
        ai_label = (
            f"OpenAI Agents API 已就绪（agent_id={st['agentId'] or 'inline'}，私有条目自动拦截外发）"
            if st["externalAvailable"]
            else "零密钥离线模式（可直接阅读、划词批注、实体关系图、本地检索与双文摘录）"
        )
        print("=" * 72)
        print(
            "  Orbisarium 个人研究工作台（真实工作库模式 · 只读投影）已启动"
            if mode_tag == "workspace"
            else "  Orbisarium 阅读台（隔离演示模式 · 7 篇样例）已启动"
        )
        print(f"  访问地址：{url}")
        print(f"  模型模式：{ai_label}")
        if mode_tag == "workspace":
            print(f"  只读原库：{source_root}（mode=ro，零写入）")
            print(f"  旁路状态：{overlay_display}")
        else:
            print(f"  数据目录：{overlay_display}")
        print("  停止方式：在此窗口按 Ctrl+C")
        print("=" * 72, flush=True)

        if not args.no_browser:
            _open_browser_when_ready(url, f"http://127.0.0.1:{port}/api/v1/workbench/reading-stream")

        import uvicorn

        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
        return 0
    finally:
        if temp_overlay is not None:
            temp_overlay.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
