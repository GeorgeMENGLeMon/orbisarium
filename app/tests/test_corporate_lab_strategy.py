from __future__ import annotations

from getinfo.intelligence.corporate_lab_strategy import build_corporate_lab_strategy


def test_build_corporate_lab_strategy_extracts_lab_resource_and_pain_fields() -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": "norm_openai_codex",
                "title": "OpenAI Codex updates: goal mode, browser annotations, and Automations",
                "summary": "OpenAI Codex release notes point to long-running agent workflow, computer use, trace, and developer platform work.",
                "url": "https://help.openai.com/en/articles/6825453-chatgpt-release-notes",
                "source_name": "OpenAI Help",
                "source_type": "release_notes",
                "source_platform": "official",
            },
            {
                "normalized_event_id": "norm_claude_code",
                "title": "Claude Code hooks, skills, MCP, and context engineering",
                "summary": "Anthropic developer docs mention hooks, skills, context, tool permissions, and SDK integration.",
                "url": "https://docs.anthropic.com/en/docs/claude-code",
                "source_name": "Anthropic Docs",
                "source_type": "official_docs",
                "source_platform": "official",
            },
            {
                "normalized_event_id": "norm_msra",
                "title": "Microsoft Research Asia agent and AI systems work",
                "summary": "MSRA research page and Microsoft developer platform signals connect AutoGen, Semantic Kernel, and AI systems.",
                "url": "https://www.microsoft.com/en-us/research/lab/microsoft-research-asia/",
                "source_name": "Microsoft Research Asia",
                "source_type": "research_page",
                "source_platform": "official",
            },
            {
                "normalized_event_id": "norm_capex",
                "title": "AI datacenter capex and GPU supply pressure",
                "summary": "Cloud vendors discuss capex, datacenter, GPU cluster, power, margin, and earnings guidance.",
                "url": "https://example.com/ai-capex",
                "source_name": "Market Dashboard",
                "source_type": "market_data",
                "source_platform": "finance",
            },
            {
                "normalized_event_id": "norm_issue",
                "title": "Developer issue: context lost and tool failed after retry",
                "summary": "GitHub issue reports missing context, auth friction, timeout, and tool failed traces.",
                "url": "https://github.com/example/project/issues/1",
                "source_name": "GitHub Issues",
                "source_type": "github_issue",
                "source_platform": "github",
            },
        ],
        "source_documents": [
            {
                "document_id": "doc_openai",
                "chunk_id": "chunk_openai_0",
                "title": "Codex release notes",
                "source_url": "https://help.openai.com/en/articles/6825453-chatgpt-release-notes",
                "chunk_text": "Codex goal mode, appshots, browser annotations, automation, and computer use improve agent runtime reliability.",
                "extraction_method": "official_page",
            }
        ],
        "publications": [],
        "edges": [],
    }

    result = build_corporate_lab_strategy(
        context,
        topic={"id": "topic_agent_runtime", "title": "Agent runtime and lab strategy"},
    )

    lab_names = {lab["name"] for lab in result["lab_strategy_card"]["labs"]}
    vector_ids = {vector["vector_id"] for vector in result["cross_lab_movement_map"]["movement_vectors"]}
    pain_ids = {pain["pain_point_id"] for pain in result["developer_pain_points"]}

    assert {"OpenAI", "Anthropic", "Microsoft / MSR"}.issubset(lab_names)
    assert "agent_runtime" in vector_ids
    assert "developer_platform" in vector_ids
    assert result["resource_allocation_signal"]["compute_capex_signals"]
    assert "context_memory_fragility" in pain_ids
    assert "tool_permission_friction" in pain_ids
    assert result["lab_strategy_card"]["confidence"] in {"medium", "high"}
