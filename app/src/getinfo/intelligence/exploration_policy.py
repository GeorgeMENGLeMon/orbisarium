from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from getinfo.utils import load_data


DEFAULT_POLICY = {
    "defaults": {
        "max_rounds": 3,
        "max_results_per_provider": 4,
        "min_distinct_sources": 3,
        "max_follow_up_queries": 4,
        "min_rounds_before_convergence": 1,
    },
    "caps": {
        "max_rounds": 8,
        "max_results_per_provider": 8,
        "min_distinct_sources": 8,
        "max_follow_up_queries": 6,
    },
    "priority_adjustments": {
        "p0": {"add_rounds": 1, "add_results_per_provider": 1, "add_distinct_sources": 1},
        "p1": {},
        "p2": {"add_rounds": -1, "add_distinct_sources": -1},
    },
    "generator_adjustments": {},
    "task_type_rules": {},
}


def _loads(raw: object) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        data = json.loads(str(raw))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def load_exploration_depth_policy(path: str | Path | None) -> dict[str, Any]:
    if not path:
        return DEFAULT_POLICY
    p = Path(path)
    if not p.exists():
        return DEFAULT_POLICY
    try:
        data = load_data(p)
    except Exception:
        return DEFAULT_POLICY
    merged = dict(DEFAULT_POLICY)
    for key in ("defaults", "caps", "priority_adjustments", "generator_adjustments", "task_type_rules"):
        if isinstance(data.get(key), dict):
            base = dict(merged.get(key, {}))
            base.update(data[key])
            merged[key] = base
    return merged


def _int_value(value: object, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _apply_additions(budget: dict[str, int], adjustment: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    mapping = {
        "add_rounds": "max_rounds",
        "add_results_per_provider": "max_results_per_provider",
        "add_distinct_sources": "min_distinct_sources",
        "add_follow_up_queries": "max_follow_up_queries",
    }
    for add_key, target_key in mapping.items():
        if add_key in adjustment:
            budget[target_key] = max(0, budget[target_key] + _int_value(adjustment.get(add_key), 0))
    reason = adjustment.get("reason")
    if reason:
        reasons.append(str(reason))
    return reasons


def resolve_exploration_depth_budget(
    task: dict[str, Any],
    *,
    policy: dict[str, Any],
    default_max_rounds: int,
    default_max_results_per_provider: int,
    hard_max_rounds: int | None = None,
) -> dict[str, Any]:
    defaults = policy.get("defaults") if isinstance(policy.get("defaults"), dict) else {}
    caps = policy.get("caps") if isinstance(policy.get("caps"), dict) else {}
    task_type_rules = policy.get("task_type_rules") if isinstance(policy.get("task_type_rules"), dict) else {}
    priority_adjustments = policy.get("priority_adjustments") if isinstance(policy.get("priority_adjustments"), dict) else {}
    generator_adjustments = policy.get("generator_adjustments") if isinstance(policy.get("generator_adjustments"), dict) else {}

    task_type = str(task.get("task_type") or "")
    priority = str(task.get("priority") or "p1")
    task_json = _loads(task.get("task_json"))
    generated_by = str(task_json.get("generated_by") or "")
    rules = task_type_rules.get(task_type) if isinstance(task_type_rules.get(task_type), dict) else {}

    budget = {
        "max_rounds": _int_value(rules.get("max_rounds"), _int_value(defaults.get("max_rounds"), default_max_rounds)),
        "max_results_per_provider": _int_value(
            rules.get("max_results_per_provider"),
            _int_value(defaults.get("max_results_per_provider"), default_max_results_per_provider),
        ),
        "min_distinct_sources": _int_value(rules.get("min_distinct_sources"), _int_value(defaults.get("min_distinct_sources"), 3)),
        "max_follow_up_queries": _int_value(rules.get("max_follow_up_queries"), _int_value(defaults.get("max_follow_up_queries"), 4)),
        "min_rounds_before_convergence": _int_value(
            rules.get("min_rounds_before_convergence"),
            _int_value(defaults.get("min_rounds_before_convergence"), 1),
        ),
    }
    reasons = [f"task_type:{task_type}" if task_type else "task_type:unknown"]
    priority_adjustment = priority_adjustments.get(priority)
    if isinstance(priority_adjustment, dict):
        reasons.extend(_apply_additions(budget, priority_adjustment))
        reasons.append(f"priority:{priority}")
    generator_adjustment = generator_adjustments.get(generated_by)
    if isinstance(generator_adjustment, dict):
        reasons.extend(_apply_additions(budget, generator_adjustment))
        reasons.append(f"generated_by:{generated_by}")

    hard_caps = {
        "max_rounds": _int_value(caps.get("max_rounds"), 8),
        "max_results_per_provider": _int_value(caps.get("max_results_per_provider"), 8),
        "min_distinct_sources": _int_value(caps.get("min_distinct_sources"), 8),
        "max_follow_up_queries": _int_value(caps.get("max_follow_up_queries"), 6),
    }
    for key, cap in hard_caps.items():
        budget[key] = max(0, min(budget[key], cap))
    if hard_max_rounds is not None:
        contract_cap = max(1, int(hard_max_rounds))
        budget["max_rounds"] = min(budget["max_rounds"], contract_cap)
        reasons.append(f"contract_hard_max_rounds:{contract_cap}")
    budget["max_rounds"] = max(1, budget["max_rounds"])
    budget["max_results_per_provider"] = max(1, budget["max_results_per_provider"])
    budget["min_distinct_sources"] = max(1, budget["min_distinct_sources"])
    budget["max_follow_up_queries"] = max(1, budget["max_follow_up_queries"])
    budget["min_rounds_before_convergence"] = max(0, min(budget["min_rounds_before_convergence"], budget["max_rounds"] - 1))

    return {
        **budget,
        "task_type": task_type,
        "priority": priority,
        "generated_by": generated_by,
        "reasons": list(dict.fromkeys(reasons)),
    }
