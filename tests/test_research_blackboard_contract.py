from __future__ import annotations

import json
from pathlib import Path


def test_research_institute_cycle_compiles_blackboard_after_portfolio() -> None:
    contract = json.loads(Path("contracts/research-institute-cycle.yaml").read_text(encoding="utf-8"))
    steps = {step["id"]: step for step in contract["steps"]}
    step_ids = [step["id"] for step in contract["steps"]]

    assert steps["compile_research_blackboard"] == {
        "id": "compile_research_blackboard",
        "type": "research_blackboard.compile",
        "topic_limit": 24,
    }
    assert steps["schedule_research_blackboard_followups"] == {
        "id": "schedule_research_blackboard_followups",
        "type": "research_blackboard.schedule",
        "topic_limit": 24,
        "limit": 40,
    }
    assert step_ids.index("compile_institute_portfolio") < step_ids.index("compile_research_blackboard")
    assert step_ids.index("compile_research_blackboard") < step_ids.index("schedule_research_blackboard_followups")
    assert step_ids.index("schedule_research_blackboard_followups") < step_ids.index("compile_experiment_backlog")
    assert contract["artifacts"]["research_blackboard"] is True


def test_exploration_backlog_materializes_blackboard_followups_before_scheduling() -> None:
    contract = json.loads(Path("contracts/exploration-backlog.yaml").read_text(encoding="utf-8"))
    steps = {step["id"]: step for step in contract["steps"]}
    step_ids = [step["id"] for step in contract["steps"]]

    assert steps["normalize_exploration_task_queries"] == {
        "id": "normalize_exploration_task_queries",
        "type": "exploration.normalize_queries",
        "limit": 2000,
    }
    assert steps["schedule_research_blackboard_followups"] == {
        "id": "schedule_research_blackboard_followups",
        "type": "research_blackboard.schedule",
        "topic_limit": 24,
        "limit": 40,
    }
    assert step_ids.index("normalize_exploration_task_queries") < step_ids.index("schedule_research_blackboard_followups")
    assert step_ids.index("schedule_research_blackboard_followups") < step_ids.index("schedule_public_exploration_backlog")
    assert step_ids.index("schedule_public_exploration_backlog") < step_ids.index("execute_queued_public_exploration")


def test_exploration_backlog_prioritizes_source_universe_before_general_backlog() -> None:
    contract = json.loads(Path("contracts/exploration-backlog.yaml").read_text(encoding="utf-8"))
    steps = {step["id"]: step for step in contract["steps"]}
    step_ids = [step["id"] for step in contract["steps"]]

    assert steps["schedule_source_universe_exploration"] == {
        "id": "schedule_source_universe_exploration",
        "type": "exploration.schedule",
        "limit": 30,
        "budget_points": 16,
        "execute_private": False,
        "generated_by": "source_universe.plan",
    }
    assert steps["execute_source_universe_exploration"]["limit"] == 6
    assert steps["execute_source_universe_exploration"]["generated_by"] == "source_universe.plan"
    assert steps["execute_source_universe_exploration"]["require_queued"] is True
    assert steps["execute_source_universe_exploration"]["max_wall_seconds"] >= 300
    assert steps["execute_queued_public_exploration"].get("generated_by") is None

    assert step_ids.index("schedule_research_blackboard_followups") < step_ids.index("schedule_source_universe_exploration")
    assert step_ids.index("schedule_source_universe_exploration") < step_ids.index("execute_source_universe_exploration")
    assert step_ids.index("execute_source_universe_exploration") < step_ids.index("schedule_public_exploration_backlog")
    assert step_ids.index("schedule_public_exploration_backlog") < step_ids.index("execute_queued_public_exploration")
