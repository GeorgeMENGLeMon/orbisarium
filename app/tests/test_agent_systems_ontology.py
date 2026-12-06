from __future__ import annotations

from pathlib import Path

from getinfo.intelligence.agent_systems_ontology import (
    AGENT_SYSTEMS_BRANCH_IDS,
    load_agent_systems_ontology,
)


ROOT = Path(__file__).resolve().parents[1]


def test_agent_systems_ontology_has_eight_research_complete_branches() -> None:
    ontology = load_agent_systems_ontology(ROOT / "config" / "agent-systems-ontology.yaml")

    assert ontology.domain_id == "agent_systems"
    assert tuple(branch.id for branch in ontology.branches) == AGENT_SYSTEMS_BRANCH_IDS
    assert len(ontology.branches) == 8
    for branch in ontology.branches:
        assert len(branch.research_questions) >= 2
        assert set(branch.required_evidence_roles) == {
            "primary_method",
            "implementation_artifact",
            "benchmark_or_evaluation",
            "contrasting_or_negative",
        }
        assert branch.minimum_documents >= 1
        assert branch.minimum_chunks >= 1
        assert branch.falsification_targets
        assert branch.seed_sources
        assert all(source.get("url") for source in branch.seed_sources)
        assert all(source.get("type") for source in branch.seed_sources)


def test_agent_systems_ontology_rejects_duplicate_or_missing_branches(tmp_path: Path) -> None:
    invalid = tmp_path / "invalid.json"
    invalid.write_text(
        """
        {
          "schemaVersion": 1,
          "domain": {"id": "agent_systems", "title": "Agent Systems"},
          "branches": [
            {
              "id": "reasoning_and_planning",
              "title": "Reasoning and planning",
              "research_questions": ["q1", "q2"],
              "required_evidence_roles": [
                "primary_method", "implementation_artifact",
                "benchmark_or_evaluation", "contrasting_or_negative"
              ],
              "minimum_documents": 1,
              "minimum_chunks": 1,
              "falsification_targets": ["f1"]
            }
          ]
        }
        """,
        encoding="utf-8",
    )

    try:
        load_agent_systems_ontology(invalid)
    except ValueError as exc:
        assert "branch set mismatch" in str(exc)
    else:
        raise AssertionError("invalid ontology should fail closed")
