from __future__ import annotations

import json
from pathlib import Path

from getinfo.reporting.dossier_enrichment import (
    render_dossier_event_markdown,
    replace_numbered_event,
    validate_dossier_artifact,
)


ROOT = Path(__file__).resolve().parents[1]


def _dossier_fixture() -> dict[str, object]:
    return {
        "record_insight_contract_version": 2,
        "source_provenance": {
            "canonical_artifact": {
                "canonical_title": "AI as a Scientific Collaborator",
                "artifact_type": "official report",
                "publisher": "OpenAI",
                "issuing_organization": "OpenAI",
                "publication_date": "2026-01",
                "primary_url": "https://cdn.openai.com/report.pdf",
                "evidence_ids": ["openai_report_2026_01"],
            }
        },
        "facts_and_background_markdown": "# 记录事实\n\nOpenAI 发布了该报告。\n\n## 来源事实\n\n采用数据不等于生产率。",
        "evidence_quotes": {
            "quote_count": 1,
            "total_quoted_source_words": 2,
            "quotes": [
                {
                    "quote": "looked different",
                    "speaker": "Ernest Ryu",
                    "thread_role": "main_source",
                    "translation_zh": "看起来有所不同。",
                    "context_zh": "描述一个帮助打开证明路径的步骤。",
                    "language_notes_zh": "`looked` 在这里表达观察到的状态变化。",
                    "locator": "PDF 第16页",
                    "canonical_source_url": "https://cdn.openai.com/report.pdf#page=16",
                    "evidence_id": "openai_report_2026_01",
                }
            ],
        },
        "source_figures": [
            {
                "title_zh": "高级科学与数学活动规模",
                "asset_path": "assets/scale.png",
                "source_url": "https://cdn.openai.com/report.pdf#page=2",
                "locator": "PDF 第2页",
                "evidential_boundary": "显示采用规模，不测量因果生产率。",
                "evidence_id": "figure_scale",
            }
        ],
        "mechanism_walkthrough_markdown": (
            "# 机制\n\n## 工具检查\n\n候选必须进入验证器。"
            "[openai_report_2026_01]"
        ),
        "learning_path_markdown": "# 学习路径\n\n## 基础\n\n区分采用、能力、工作流和结果。",
        "people_institution_lineage": {"nodes": [], "relations": [], "unresolved_relations": []},
        "people_institution_lineage_markdown": "# 人物谱系\n\n人物关系必须有证据。",
        "field_map": {
            "categories": [],
            "evidence_items": [],
            "relations": [
                {
                    "from": "adoption",
                    "to": "validated_outcome",
                    "relation": "does_not_causally_entail",
                    "evidence_ids": ["openai_report_2026_01"],
                }
            ],
        },
        "field_map_mermaid": (
            "flowchart LR\n"
            "  A[采用证据] -.->|不直接推出生产率 openai_report_2026_01| B[经验证结果]"
        ),
        "research_weaknesses_markdown": "# 研究弱点\n\n## 统计设计\n\n内部分类误差未公开。",
        "research_invention_markdown": "# 研究发明\n\n建立可审计科学协作增益账本。",
        "experiment_blueprint_markdown": "# 实验蓝图\n\n## 基线\n\n比较无 AI 与可审计协作者。",
        "implementation_path_markdown": "# 实施路径\n\n冻结任务和验证环境。",
        "validation_status_markdown": "# 当前验证状态\n\n使用规模已核验，因果生产率未验证。",
        "source_index_markdown": (
            "# 来源索引\n\n"
            "- `[openai_report_2026_01]` OpenAI 官方报告：https://cdn.openai.com/report.pdf"
        ),
        "commentary_and_judgment_markdown": "# 评论与判断\n\n采用已扩大，但不能推出普遍生产率提升。",
    }


def test_validate_dossier_artifact_requires_full_reader_sections() -> None:
    dossier = _dossier_fixture()
    dossier.pop("experiment_blueprint_markdown")

    gaps = validate_dossier_artifact(dossier)

    assert "missing_field:experiment_blueprint_markdown" in gaps


def test_validate_dossier_artifact_requires_source_reading_provenance_and_translation() -> None:
    dossier = _dossier_fixture()
    quote = dossier["evidence_quotes"]["quotes"][0]
    quote.pop("translation_zh")
    quote.pop("thread_role")

    gaps = validate_dossier_artifact(dossier)

    assert "evidence_quotes[0]:missing_translation_zh" in gaps
    assert "evidence_quotes[0]:missing_thread_role" in gaps


def test_private_full_text_reading_can_exceed_public_quote_limit_when_authorized() -> None:
    dossier = _dossier_fixture()
    first = dict(dossier["evidence_quotes"]["quotes"][0])
    first["quote"] = " ".join(["verified"] * 18)
    second = dict(first)
    second.update(
        {
            "quote": " ".join(["source"] * 18),
            "translation_zh": "第二段已核验来源文本。",
            "locator": "私人采集第 2 段",
            "evidence_id": "private_capture_segment_2",
        }
    )
    dossier["evidence_quotes"] = {
        "quote_count": 2,
        "total_quoted_source_words": 36,
        "quotes": [first, second],
    }
    dossier["source_reading_policy"] = {
        "privacy_scope": "private_personalized",
        "private_full_text_reading": True,
        "source_complete": True,
        "expected_segment_count": 2,
    }

    gaps = validate_dossier_artifact(dossier)
    rendered = render_dossier_event_markdown(
        title="Authorized private source",
        event_number=1,
        dossier=dossier,
    )

    assert "evidence_quotes:source_word_limit_exceeded" not in gaps
    assert "第二段已核验来源文本" in rendered
    assert "精读覆盖：2/2 个已核验段落" in rendered


def test_incomplete_source_reading_emits_visible_coverage_and_repair_note() -> None:
    dossier = _dossier_fixture()
    dossier["source_reading_policy"] = {
        "privacy_scope": "public",
        "private_full_text_reading": False,
        "source_complete": False,
        "expected_segment_count": 3,
    }

    rendered = render_dossier_event_markdown(
        title="Incomplete source",
        event_number=1,
        dossier=dossier,
    )

    assert "精读覆盖：1/3 个已核验段落" in rendered
    assert "尚缺 2 个原文段落" in rendered
    assert "不会根据摘要或模型记忆补写" in rendered


def test_record_dossier_prompt_separates_reader_narrative_from_evidence_audit() -> None:
    prompt = (ROOT / "config" / "prompts" / "record-research-dossier-v2.md").read_text(
        encoding="utf-8"
    )

    assert "reader narrative" in prompt
    assert "experiment, intended claim, and observed bottleneck" in prompt
    assert "evidence-strength table" in prompt
    assert "author self-report" in prompt
    assert "long-form event narrative" in prompt
    assert "one verified source sentence per item" in prompt
    assert "never reconstruct source wording from a summary" in prompt
    assert "single-event dossier renders every supplied reading item expanded" in prompt
    assert "daily brief selects only the key reading items" in prompt


def test_render_dossier_event_preserves_full_sections_without_breaking_event_heading_levels() -> None:
    rendered = render_dossier_event_markdown(
        title="AI as a Scientific Collaborator",
        event_number=1,
        dossier=_dossier_fixture(),
    )

    assert rendered.startswith("### 1. AI as a Scientific Collaborator\n")
    assert "#### 事件与背景" in rendered
    assert "##### 来源事实" in rendered
    assert "\n## 来源事实" not in rendered
    assert "#### 原文逐句精读" in rendered
    assert "##### 01 · 主来源" in rendered
    assert "looked different" in rendered
    assert "###### 中文翻译" in rendered
    assert "> 看起来有所不同。" in rendered
    assert "###### 语境解释" in rendered
    assert "###### 英语阅读提示" in rendered
    source_reading = rendered.split("#### 原文逐句精读", 1)[1].split(
        "#### 来源附件", 1
    )[0]
    assert "PDF 第16页" in source_reading
    source_attachments = rendered.split("#### 来源附件", 1)[1].split(
        "#### 技术 / 论文 / 机制讲解", 1
    )[0]
    assert "（证据：" not in source_attachments
    assert "证据：`figure_scale`" not in source_attachments
    assert "![高级科学与数学活动规模](assets/scale.png)" in rendered
    assert "```mermaid\nflowchart LR" in rendered
    mermaid = rendered.split("```mermaid\n", 1)[1].split("\n```", 1)[0]
    assert "openai_report_2026_01" not in mermaid
    assert "不直接推出生产率" in mermaid
    assert "图谱证据保留在本节正文与 Source Index" in rendered
    before_source_index = rendered.split("#### Source Index", 1)[0]
    assert "[openai_report_2026_01]" not in before_source_index
    assert "[OpenAI 官方报告](https://cdn.openai.com/report.pdf)" in before_source_index
    assert "[打开原始来源 ↗](https://cdn.openai.com/report.pdf)" in rendered
    assert "。https://cdn.openai.com/report.pdf" not in rendered
    assert rendered.index("#### 事件与背景") < rendered.index("#### 原文逐句精读")
    assert rendered.index("#### 原文逐句精读") < rendered.index("#### 来源附件")
    assert "#### 证据强度与结论边界" in rendered
    assert "#### 验证状态与待补证据" not in rendered
    assert rendered.index("#### 研究落点") < rendered.index("#### 评论与判断")
    assert rendered.rstrip().endswith("[AI as a Scientific Collaborator](https://cdn.openai.com/report.pdf)")


def test_replace_numbered_event_changes_only_the_selected_event() -> None:
    source = """# Daily

## Recent Signals

### Artificial Intelligence

### 1. Old first event

#### 事件与背景

Old body.

### 2. Second event

#### 事件与背景

Keep this body.

## Paper Radar

Keep radar.
"""
    replacement = render_dossier_event_markdown(
        title="AI as a Scientific Collaborator",
        event_number=1,
        dossier=_dossier_fixture(),
    )

    rendered = replace_numbered_event(source, event_number=1, replacement=replacement)

    assert "Old body." not in rendered
    assert "### 2. Second event" in rendered
    assert "Keep this body." in rendered
    assert "## Paper Radar" in rendered
    assert "Keep radar." in rendered


def test_karpathy_commentary_explains_artifact_synthesis_and_world_model_boundary() -> None:
    dossier_path = (
        ROOT
        / "output"
        / "reader-topic-first-preview"
        / "karpathy-opus5-lotr-world"
        / "karpathy-opus5-lotr-world.dossier.json"
    )
    dossier = json.loads(dossier_path.read_text(encoding="utf-8"))
    commentary = dossier["commentary_and_judgment_markdown"]

    assert "长程程序合成器" in commentary
    assert "确定性 Three.js 程序" in commentary
    assert "artifact-level evaluation" in commentary
    assert "不是一个学得的 world model" in commentary
    assert "多模态审查" in commentary

    rendered = render_dossier_event_markdown(
        title="Karpathy x Opus 5",
        event_number=1,
        dossier=dossier,
    )
    judgment = rendered.split("#### 评论与判断", 1)[1]
    assert "长程程序合成器" in judgment
    assert "不是一个学得的 world model" in judgment
