from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.intelligence.target_radar import sync_target_radar_registry
from getinfo.intelligence.target_radar_analysis import analyze_target_radar_daily
from getinfo.storage.sqlite_capsule import init_sqlite


def test_target_radar_analysis_uses_cpa_then_public_only_deepseek_review(
    tmp_path: Path,
    monkeypatch,
) -> None:
    database = init_sqlite(tmp_path / "target-radar.sqlite")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    sync_target_radar_registry(connection, repo_root=Path(__file__).resolve().parents[1])
    connection.execute(
        """
        INSERT INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES ('event_one', 'src_x_karpathy', 'https://x.com/karpathy/status/1',
                'Public agent update', '2026-08-31T02:00:00Z',
                '{"privacy_level":"public"}',
                '{"published_at":"2026-08-31T09:30:00+08:00"}')
        """
    )
    connection.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES ('norm_one', 'event_one', 'https://x.com/karpathy/status/1', 'fp-one',
                '{"published_at":"2026-08-31T09:30:00+08:00", "summary":"A public technical claim."}')
        """
    )
    connection.execute(
        """
        INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
        VALUES ('event_one', 'person_andrej_karpathy', 'author', 1.0, 'owned source')
        """
    )
    connection.commit()
    calls: list[dict[str, object]] = []

    def fake_agent(**kwargs):
        calls.append(kwargs)
        if kwargs["agent_id"] == "target_radar_synthesis_agent":
            return {
                "items": [
                    {
                        "eventId": "event_one",
                        "factSummary": "A verified public update.",
                        "factSummaryZh": "一条已核实的公开动态（verified public update）。",
                        "significance": "It changes the agent workflow frontier.",
                        "significanceZh": "它改变了智能体工作流（agent workflow）的前沿。",
                        "relationshipSignals": [],
                        "confidence": 0.91,
                        "sourceUrls": ["https://x.com/karpathy/status/1"],
                    }
                ],
                "crossSignals": [],
                "unresolvedGaps": [],
                "_ai": {"status": "pass", "provider": "cpa_chatgpt", "model": "gpt-5.6-sol"},
            }
        return {
            "verdict": "pass",
            "itemReviews": [{"eventId": "event_one", "status": "supported", "notes": ""}],
            "unsupportedClaims": [],
            "_ai": {"status": "pass", "provider": "deepseek", "model": "deepseek-v4-pro"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.target_radar_analysis.run_ai_json_agent",
        fake_agent,
    )

    result = analyze_target_radar_daily(
        connection,
        artifact_dir=tmp_path / "artifacts",
        run_id="target-radar-run",
        now="2026-08-31T23:00:00+08:00",
    )

    assert result["status"] == "pass"
    assert result["analysisStatus"] == "complete"
    assert [call["mode"] for call in calls] == ["dynamic", "dynamic"]
    assert [call["agent_id"] for call in calls] == [
        "target_radar_synthesis_agent",
        "target_radar_public_review_agent",
    ]
    assert calls[0]["evidence_pack"]["privacy_scope"] == "public"
    assert calls[0]["evidence_pack"]["activities"][0]["summary"] == "A public technical claim."
    assert "factSummaryZh" in calls[0]["output_contract"]["items"][0]
    assert "significanceZh" in calls[0]["output_contract"]["items"][0]
    assert "preserve key English" in calls[0]["task"]
    assert "natural reader prose" in calls[0]["task"]
    assert "Source-bounded fact" in calls[0]["task"]
    assert "Do not begin" in calls[0]["task"]
    assert calls[1]["evidence_pack"]["privacy_scope"] == "public"
    assert calls[1]["evidence_pack"]["privateEvidenceIncluded"] is False
    assert result["providerStatus"]["cpa"]["model"] == "gpt-5.6-sol"
    assert result["providerStatus"]["deepseek"]["model"] == "deepseek-v4-pro"
    assert (tmp_path / "artifacts" / "target-radar-analysis.json").exists()
    connection.close()


def test_target_radar_analysis_batches_large_daily_selection_before_review(
    tmp_path: Path,
    monkeypatch,
) -> None:
    selected = [
        {
            "id": f"event_{index}",
            "targetId": "person_andrej_karpathy",
            "targetName": "Andrej Karpathy",
            "targetType": "person",
            "targetBucket": "person",
            "role": "author",
            "scope": "official",
            "title": f"Public update {index}",
            "summary": f"Public summary {index}",
            "url": f"https://example.com/event_{index}",
            "sourceId": "src_karpathy_x",
            "publishedAt": "2026-08-31T08:00:00+08:00",
            "observedAt": "2026-08-31T08:05:00+08:00",
            "timestampBasis": "published_at",
            "confidence": 0.95,
        }
        for index in range(6)
    ]
    snapshot = {
        "status": "pass",
        "date": "2026-08-31",
        "timezone": "Asia/Shanghai",
        "selectedActivity": selected,
        "selectedActivityCount": len(selected),
    }
    calls: list[dict[str, object]] = []

    def fake_agent(**kwargs: object) -> dict[str, object]:
        calls.append(kwargs)
        if kwargs["agent_id"] == "target_radar_synthesis_agent":
            activities = kwargs["evidence_pack"]["activities"]
            return {
                "items": [
                    {
                        "eventId": item["eventId"],
                        "factSummary": f"Fact for {item['eventId']}",
                        "factSummaryZh": f"{item['eventId']} 的事实。",
                        "significance": f"Significance for {item['eventId']}",
                        "significanceZh": f"{item['eventId']} 的重要性。",
                        "evidenceBoundary": "No benchmark supplied.",
                        "evidenceBoundaryZh": "未提供基准测试。",
                        "relationshipSignals": [],
                        "confidence": 0.9,
                        "sourceUrls": [item["sourceUrl"]],
                    }
                    for item in activities
                ],
                "crossSignals": [],
                "unresolvedGaps": [],
                "_ai": {
                    "status": "pass",
                    "provider": "cpa_chatgpt",
                    "model": "gpt-5.6-sol",
                    "reasoning_effort": "max",
                },
            }
        return {
            "verdict": "pass",
            "itemReviews": [],
            "unsupportedClaims": [],
            "_ai": {
                "status": "pass",
                "provider": "siliconflow",
                "model": "account/review-model",
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.target_radar_analysis.build_target_radar_daily_snapshot",
        lambda *_args, **_kwargs: snapshot,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.target_radar_analysis.run_ai_json_agent",
        fake_agent,
    )

    connection = sqlite3.connect(":memory:")
    try:
        result = analyze_target_radar_daily(
            connection,
            artifact_dir=tmp_path,
            run_id="target-radar-batched-test",
            analysis_batch_size=5,
        )
    finally:
        connection.close()

    synthesis_calls = [
        call for call in calls if call["agent_id"] == "target_radar_synthesis_agent"
    ]
    review_calls = [
        call for call in calls if call["agent_id"] == "target_radar_public_review_agent"
    ]
    assert [len(call["evidence_pack"]["activities"]) for call in synthesis_calls] == [5, 1]
    assert len(review_calls) == 1
    assert len(result["primary"]["items"]) == 6
    assert result["primary"]["_ai"]["status"] == "pass"
    assert result["primary"]["_ai"]["batchCount"] == 2
    assert result["providerStatus"]["review"]["provider"] == "siliconflow"
    assert result["analysisStatus"] == "complete"
