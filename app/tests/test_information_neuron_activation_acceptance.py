from __future__ import annotations

from pathlib import Path

from getinfo.runtime.information_neuron_activation_acceptance import (
    run_information_neuron_activation_acceptance,
)


def test_information_neuron_activation_acceptance_writes_source_gap_artifact(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "config").mkdir()
    (repo / "config" / "exploration-depth-policy.yaml").write_text(
        """
{
  "defaults": {
    "max_rounds": 3,
    "max_results_per_provider": 4,
    "min_distinct_sources": 3,
    "max_follow_up_queries": 4,
    "min_rounds_before_convergence": 1
  },
  "priority_adjustments": {
    "p0": {"add_rounds": 1, "add_results_per_provider": 1, "add_distinct_sources": 1}
  },
  "task_type_rules": {
    "source_universe_gap_expansion": {
      "max_rounds": 6,
      "max_results_per_provider": 6,
      "min_distinct_sources": 6,
      "max_follow_up_queries": 6,
      "min_rounds_before_convergence": 2
    }
  },
  "caps": {
    "max_rounds": 8,
    "max_results_per_provider": 8,
    "min_distinct_sources": 8,
    "max_follow_up_queries": 6
  }
}
""".strip(),
        encoding="utf-8",
    )

    result = run_information_neuron_activation_acceptance(
        repo_root=repo,
        profile_name="local_dev",
        timestamp="2026-06-18T00:00:00+00:00",
    )

    assert result["status"] == "pass"
    assert result["summary"]["sourceGapTaskGenerated"] is True
    assert result["summary"]["sourceGapSynapseGenerated"] is True
    assert "too_few_distinct_sources" in result["summary"]["coverageGaps"]
    assert result["summary"]["maxRounds"] >= 6
    assert result["summary"]["minDistinctSources"] >= 6
    assert Path(result["artifactPath"]).exists()
