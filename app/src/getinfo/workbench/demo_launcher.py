"""Zero-friction launcher (`orbi-run`) for Orbisarium Workbench + Agents API Demo.

Works out-of-the-box with zero API key (offline LocalExcerptRuntime) and
automatically unlocks OpenAI Agents API when `.env.local` or `OPENAI_API_KEY`
is configured. Supports automatic free-port selection, browser auto-open,
Local Graph projection, real V1->V2 revision simulation, and UTF-16 block mapping.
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
from markdown_it import MarkdownIt

from getinfo.workbench.agent_runtime import (
    AuthorizedSource,
    InvestigationService,
    OpenAIAgentsApiRuntime,
    load_local_agent_config,
)
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.investigation_routes import install_investigation_routes
from getinfo.workbench.reading_stream import section_views, split_source_sections


DEMO_UI = Path(__file__).resolve().with_name("demo_ui.html")
APP_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = APP_ROOT.parent

SEED_ARTICLES = (
    (
        "https://azure.microsoft.com/en-us/blog/azure-cobalt-200-vms-now-available-proven-on-real-workloads-and-built-for-the-agentic-era/",
        "Azure Cobalt 200：面向 Agent 工具执行负载的基准说明（课程核查材料）",
        "Microsoft Azure",
        "2026-11-18",
        """## 基准结论与口径

微软在官方发布中对比了新一代 Azure Cobalt 200 与前代 Cobalt 100 虚拟机，报告称部分 AI Agent 工具执行类负载的性能最高达到对照组的 1.5 倍。

这里的「最高 1.5 倍」指特定工具执行类基准在峰值条件下的对比结果，并非所有工作负载的平均提速，也没有度量真实生产事故从告警到确认恢复的端到端耗时。

## 仍需核对的适用条件

原文摘录未给出单次请求的尾延迟分布、并发规模差异、网络抖动或人工审批环节的耗时。如果团队想把该基准迁移到自身值班系统，仍需在一致的虚拟机规格与并发条件下补测端到端时间线。""",
    ),
    (
        "https://developers.openai.com/blog/production-monitoring-with-codex",
        "OpenAI 生产值班监控案例：从告警取证到人工批准恢复（课程核查材料）",
        "OpenAI Developers",
        "2026-10-22",
        """## 事故处置的关键步骤

在生产服务告警触发后，值班流程依次经过日志与指标检索、部署变更核对、根因假设排查与修复方案拟定。涉及线上配置或回滚的关键改动必须由人类工程师显式批准，不得由模型自动生效。

## 恢复确认与未知环节

改动执行后，工程师仍需持续观察监控指标与恢复信号，确认服务稳定才关闭告警。文章说明了各步骤为何存在以及为何保留人工审批门，但没有报告同一批事故在不同算力机型上的分段耗时对照。""",
    ),
    (
        "https://github.com/Dao-AILab/flash-attention",
        "FlashAttention-2 计算吞吐基准读图对照（课程核查材料）",
        "Dao-AILab",
        "2024-07-15",
        """## 同一测试条件下的吞吐对比

在 A100 80GB GPU 上、不使用因果掩码、注意力头维度为 64 且序列长度为 4k 时，PyTorch 标准实现的前向与反向合计吞吐约为 45 TFLOPs/s，而 FlashAttention-2 约为 171 TFLOPs/s。纵轴量的是算子计算吞吐率，不是单次外部请求的端到端等待时间。

## 版本与板型说明核对

同一仓库修订中，基准图题将硬件标注为 A100 SXM4，而 README 说明文字写作 SXM5。阅读基准时应保留原始修订出处并把板型差异记为待核对条件，不能在笔记中任选一种写成已确认事实。""",
    ),
)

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
):
    state_root = Path(state_root).expanduser().resolve()
    app = create_workbench_app(state_root, start_worker=False)
    store = app.state.workbench

    if not store.timeline(view="all")["items"]:
        for url, title, publisher, published_at, body in SEED_ARTICLES:
            store.save_article(
                Article(
                    url=url,
                    title=title,
                    body=body,
                    payload=body.encode("utf-8"),
                    content_type="text/markdown",
                    author=publisher,
                    published_at=published_at,
                    source_label=publisher,
                ),
                origin="demo_seed",
            )

    resolved_env = _resolve_env_file(env_path)
    cfg = load_local_agent_config(resolved_env)
    effective_proxy = proxy_url or cfg["proxy_url"]
    external_runtime = None
    if cfg["api_key"]:
        external_runtime = OpenAIAgentsApiRuntime(
            api_key=cfg["api_key"],
            agent_id=cfg["agent_id"],
            proxy_url=effective_proxy,
        )

    service = InvestigationService(store.db, external_runtime=external_runtime)
    app.state.investigation_service = service

    def resolve_source(item_id: str, version_id: str) -> AuthorizedSource:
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
        """Build Local Graph projection (Publishers, Versioned Sources, Saved Drafts, and Evidence Gaps)."""
        items = store.timeline(view="all")["items"]
        runs = service.list_runs(limit=6)
        nodes: list[dict] = []
        edges: list[dict] = []
        pub_ids: dict[str, str] = {}
        item_by_keyword: dict[str, str] = {}

        for it in items:
            pub_name = it.get("sourceLabel") or it.get("author") or "Source"
            pub_id = pub_ids.setdefault(pub_name, f"pub_{len(pub_ids) + 1}")
            annots = store.annotations(it["id"])
            nodes.append({
                "id": it["id"],
                "kind": "source",
                "label": it["title"].split("（")[0],
                "sublabel": f"{pub_name} · {it['versionId'][:18]}…",
                "versionId": it["versionId"],
                "saved": bool(it.get("state", {}).get("saved")),
                "activeAnnotations": len(annots["active"]),
                "staleAnnotations": annots["staleCount"],
            })
            edges.append({
                "source": pub_id,
                "target": it["id"],
                "kind": "published",
                "label": "发布原文",
            })
            if "Cobalt 200" in it["title"]:
                item_by_keyword["azure"] = it["id"]
            elif "生产值班" in it["title"]:
                item_by_keyword["openai"] = it["id"]
            elif "FlashAttention" in it["title"]:
                item_by_keyword["flash"] = it["id"]

        for pub_name, pub_id in pub_ids.items():
            nodes.insert(0, {
                "id": pub_id,
                "kind": "publisher",
                "label": pub_name,
                "sublabel": "一手发布方",
            })

        if "azure" in item_by_keyword and "openai" in item_by_keyword:
            edges.append({
                "source": item_by_keyword["azure"],
                "target": item_by_keyword["openai"],
                "kind": "cross_check",
                "label": "局部提速 vs 整次处置对照",
            })
            gap_id = "gap_e2e_timing"
            nodes.append({
                "id": gap_id,
                "kind": "gap",
                "label": "缺失证据：同类事故分段耗时",
                "sublabel": "需补测告警→审批→恢复时间线",
            })
            edges.append({
                "source": item_by_keyword["openai"],
                "target": gap_id,
                "kind": "evidence_gap",
                "label": "未覆盖条件",
            })
        if "flash" in item_by_keyword and "azure" in item_by_keyword:
            edges.append({
                "source": item_by_keyword["flash"],
                "target": item_by_keyword["azure"],
                "kind": "benchmark_ref",
                "label": "基准口径读图对照",
            })

        # Add live saved investigation drafts & their Kernel-verified local citations
        for run in runs[:4]:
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
        return FileResponse(DEMO_UI)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="orbi-run",
        description="一键启动 Orbisarium 本地研究工作台与受控 Agents API 演示。",
    )
    parser.add_argument("--port", type=int, default=5260, help="首选本地端口（被占用时自动递增）")
    parser.add_argument(
        "--state",
        type=Path,
        default=APP_ROOT / ".runtime/orbisarium-demo",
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
            assert client.get("/").status_code == 200
            items = client.get("/api/v1/workbench/timeline").json()["items"]
            graph = client.get("/api/v1/workbench/demo/graph").json()
            status = client.get("/api/v1/workbench/agent-investigations/status").json()
        print(
            f"OK | items={len(items)} | graphNodes={len(graph['nodes'])} | "
            f"externalAvailable={status['externalAvailable']} | agentId={status['agentId']}"
        )
        return 0

    port = _find_available_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    mode_label = (
        f"OpenAI Agents API 已就绪（agent_id={st['agentId'] or 'inline'}，勾选外发后触发）"
        if st["externalAvailable"]
        else "离线本地模式（未配置 API Key，可直接使用阅读、批注与本地双文摘录）"
    )
    print("=" * 64)
    print("  Orbisarium 研究工作台已启动")
    print(f"  访问地址：{url}")
    print(f"  运行模式：{mode_label}")
    print(f"  数据目录：{args.state.expanduser().resolve()}")
    print("  停止方式：在此窗口按 Ctrl+C")
    print("=" * 64, flush=True)

    if not args.no_browser:
        _open_browser_when_ready(url, f"http://127.0.0.1:{port}/api/v1/workbench/agent-investigations/status")

    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
