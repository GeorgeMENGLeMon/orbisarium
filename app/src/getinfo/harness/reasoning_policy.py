from __future__ import annotations


REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
_RANK = {effort: rank for rank, effort in enumerate(REASONING_EFFORTS)}


def normalize_reasoning_effort(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized == "mid":
        normalized = "medium"
    if normalized not in _RANK:
        raise ValueError(f"unsupported reasoning effort: {normalized}")
    return normalized


def enforce_model_reasoning_effort(model: str, requested: str) -> str:
    effort = normalize_reasoning_effort(requested)
    normalized_model = str(model or "").strip().lower()
    if normalized_model in {"gpt-5.6-sol", "gpt-6-sol", "gpt-6.1-sol"}:
        minimum, maximum = "medium", "xhigh"
    elif normalized_model == "gpt-5.6-terra":
        minimum, maximum = "high", "xhigh"
    elif normalized_model in {"gpt-5.6-luna", "gpt-6-luna"}:
        minimum = maximum = "max"
    else:
        minimum, maximum = "high", "max"
    if _RANK[effort] < _RANK[minimum]:
        return minimum
    if _RANK[effort] > _RANK[maximum]:
        return maximum
    return effort


def deepseek_reasoning_effort(model: str, requested: str) -> str:
    effort = enforce_model_reasoning_effort(model, requested)
    return "max" if effort == "max" else "high"


def capability_tier_for_effort(effort: str) -> str:
    normalized = normalize_reasoning_effort(effort)
    if normalized in {"none", "minimal", "low"}:
        return "low"
    if normalized == "medium":
        return "mid"
    if normalized == "high":
        return "high"
    return "xhigh"


def siliconflow_thinking_budget(effort: str) -> int:
    normalized = normalize_reasoning_effort(effort)
    return {
        "high": 8192,
        "xhigh": 16384,
        "max": 32768,
    }.get(normalized, 8192)
