"""One-command runnable Orbisarium Workbench + Pluggable Agents API Demo.

Uses the real WorkbenchStore (SQLite + versioned SourceDocumentRepository),
same-origin session boundary, CitationVerifier, and pluggable AgentRuntime:
- Without an API key: 100% offline reading, version-bound annotations, stale
  version guard (409), and deterministic LocalExcerptRuntime (modelUsed=false).
- With OPENAI_API_KEY (+ optional ORBISARIUM_AGENT_ID) in app/.env.local or env:
  enables opt-in OpenAI Agents API (OpenAI-Beta: agents=v1) multi-source
  investigation with verbatim local citation verification and draft persistence.

Usage:
    python scripts/run_orbisarium_demo.py --port 5260
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.responses import FileResponse, Response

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


DEMO_UI = ROOT / "src/getinfo/workbench/demo_ui.html"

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


def create_demo_app(
    state_root: Path,
    *,
    env_path: Path | None = None,
    proxy_url: str | None = None,
):
    state_root = Path(state_root).expanduser().resolve()
    app = create_workbench_app(state_root, start_worker=False)
    store = app.state.workbench

    # Seed the three report-aligned case articles idempotently on first run
    existing_items = store.timeline(view="all")["items"]
    if not existing_items:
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

    cfg = load_local_agent_config(env_path)
    effective_proxy = proxy_url or cfg["proxy_url"]
    external_runtime = None
    if cfg["api_key"]:
        external_runtime = OpenAIAgentsApiRuntime(
            api_key=cfg["api_key"],
            agent_id=cfg["agent_id"],
            proxy_url=effective_proxy,
        )

    service = InvestigationService(
        store.db,
        external_runtime=external_runtime,
    )

    def resolve_source(item_id: str, version_id: str) -> AuthorizedSource:
        reader = store.reader(item_id)
        if reader["versionId"] != version_id:
            raise ValueError(
                f"Version mismatch for {item_id}: requested {version_id}, current {reader['versionId']}"
            )
        raw_sections = split_source_sections(reader["body"] or "")
        sections = section_views(raw_sections)
        return AuthorizedSource(
            item_id=reader["id"],
            version_id=reader["versionId"],
            title=reader["title"],
            publisher=reader.get("sourceLabel") or reader.get("author") or "Source",
            url=reader.get("sourceUrl"),
            sections=sections,
        )

    install_investigation_routes(app, service, resolve_source)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(DEMO_UI)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5260)
    parser.add_argument("--state", type=Path, default=ROOT / ".runtime/orbisarium-demo")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.local")
    parser.add_argument("--proxy", type=str, default=None, help="Optional HTTPS proxy URL, e.g. http://127.0.0.1:7892")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose an unprivileged port between 1024 and 65535")
    import uvicorn

    app = create_demo_app(args.state, env_path=args.env_file, proxy_url=args.proxy)
    print(f"Orbisarium Demo listening on http://127.0.0.1:{args.port}/ (state: {args.state})")
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
