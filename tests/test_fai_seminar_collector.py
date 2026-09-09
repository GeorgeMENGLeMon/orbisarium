from __future__ import annotations

import json
import sqlite3

from getinfo.collectors.common import ensure_runtime_source
from getinfo.collectors.fai_seminar import parse_fai_seminar_talks
from getinfo.collectors.source_coverage import collect_source_coverage
from getinfo.storage.sqlite_capsule import init_sqlite


FAI_FIXTURE = """
<html><body>
<br> 2024 R02 </br>
<table>
<tr><td>Time</td><td>Speaker</td><td>Talk Title</td><td>Talk Info</td><td>Paper</td><td>Video</td></tr>
<tr>
  <td>08/09</td>
  <td><a href="https://lithiumda.github.io/">黎善达</a><br>(CMU)</td>
  <td>Inference Scaling Law of Large Language Models and AIMO</td>
  <td><a href="https://example.com/talk-info">Talk Info</a></td>
  <td><a href="https://arxiv.org/abs/2408.00724">Paper</a></td>
  <td><a href="https://www.bilibili.com/video/BV1example">B站</a></td>
</tr>
<tr>
  <td>11/01</td>
  <td><a href="https://liuyong.example/">刘勇</a><br>(中国人民大学)</td>
  <td>Can RAG Enhance the LLM's Reasoning Capabilities?</td>
  <td><a href="https://example.com/rag-talk">Talk Info</a></td>
  <td></td>
  <td><a href="https://www.bilibili.com/video/BV2example">B站</a></td>
</tr>
<tr><td>12/15</td><td>NeurIPS break</td></tr>
</table>
</body></html>
"""


def test_parse_fai_seminar_table_preserves_speaker_papers_and_video() -> None:
    talks = parse_fai_seminar_talks(
        FAI_FIXTURE,
        "https://www.fai-seminar.ac.cn/FAI/previous.html",
    )

    assert len(talks) == 2
    assert talks[0].speaker == "黎善达"
    assert talks[0].institution == "CMU"
    assert talks[0].published_at == "2024-08-09T00:00:00Z"
    assert talks[0].speaker_url == "https://lithiumda.github.io/"
    assert talks[0].paper_urls == ("https://arxiv.org/abs/2408.00724",)
    assert talks[0].video_url.endswith("BV1example")
    assert "?talk=" in talks[0].canonical_url
    assert talks[1].paper_urls == ()


def test_source_coverage_collects_fai_talks_as_individual_research_events(
    tmp_path,
    monkeypatch,
) -> None:
    database_path = init_sqlite(tmp_path / "runtime.sqlite")
    monkeypatch.setattr(
        "getinfo.collectors.source_coverage.fetch_public_url_text",
        lambda _url: FAI_FIXTURE,
    )
    with sqlite3.connect(database_path) as connection:
        connection.row_factory = sqlite3.Row
        ensure_runtime_source(
            connection,
            source_id="src_fai_seminar",
            name="FAI Seminar",
            source_type="research_seminar",
            platform="web",
            collector="fai_seminar_table",
            status="candidate",
            tier=1,
            raw={
                "url": "https://www.fai-seminar.ac.cn/FAI/previous.html",
                "collector": "fai_seminar_table",
            },
        )

        result = collect_source_coverage(
            connection,
            artifact_dir=tmp_path,
            source_types=("research_seminar",),
            source_ids=("src_fai_seminar",),
            limit_per_source=5,
            run_id="fai-fixture-run",
        )
        normalized = [
            json.loads(row[0])
            for row in connection.execute(
                "SELECT normalized_json FROM normalized_events ORDER BY id"
            ).fetchall()
        ]
        documents = connection.execute(
            "SELECT canonical_url, source_id FROM source_document_records_v2 ORDER BY canonical_url"
        ).fetchall()

    assert result["event_count"] == 2
    assert all(item["record_kind"] == "individual_entry" for item in normalized)
    assert all(item["headline_eligible"] is True for item in normalized)
    assert {item["speaker_name"] for item in normalized} == {"黎善达", "刘勇"}
    assert {item["speaker_institution"] for item in normalized} == {"CMU", "中国人民大学"}
    assert all("topic_people_labs" in item["topic_ids"] for item in normalized)
    assert len(documents) == 2
    assert all(row[1] == "src_fai_seminar" for row in documents)
