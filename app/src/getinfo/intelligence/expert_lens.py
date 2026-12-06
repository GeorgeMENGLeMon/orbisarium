from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from getinfo.utils import load_data


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EXPERT_LENS_CONFIG = REPO_ROOT / "config" / "expert-lens-profiles.yaml"


def load_expert_lens_profiles(path: str | Path = DEFAULT_EXPERT_LENS_CONFIG) -> list[dict[str, Any]]:
    data = load_data(path)
    profiles = data.get("expert_lens_profiles", [])
    if not isinstance(profiles, list):
        raise ValueError(f"{path} must contain expert_lens_profiles as a list")
    return [profile for profile in profiles if isinstance(profile, dict)]


def roles_from_expert_lens_profiles(profiles: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    selected = profiles if profiles is not None else load_expert_lens_profiles()
    roles: list[dict[str, Any]] = []
    for profile in selected:
        roles.append(
            {
                "id": profile["id"],
                "name": profile.get("report_label") or profile.get("display_name") or profile["id"],
                "stance": profile.get("lens_summary", ""),
                "lens_profile": profile,
                "legacy_ids": profile.get("legacy_ids", []),
            }
        )
    return roles


def _tokenize(value: Any) -> set[str]:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return {token for token in re.findall(r"[a-zA-Z0-9_+-]{3,}", text.lower())}


def select_relevant_lenses(
    signal_context: dict[str, Any],
    profiles: list[dict[str, Any]],
    *,
    min_count: int = 3,
    max_count: int = 6,
) -> list[dict[str, Any]]:
    context_tokens = _tokenize(signal_context)
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for index, profile in enumerate(profiles):
        lens_tokens = _tokenize(
            {
                "id": profile.get("id"),
                "research_school": profile.get("research_school"),
                "lens_summary": profile.get("lens_summary"),
                "method_priors": profile.get("method_priors"),
                "long_horizon_questions": profile.get("long_horizon_questions"),
                "required_output_focus": profile.get("required_output_focus"),
                "task_rubric": profile.get("task_rubric"),
                "keywords": profile.get("keywords"),
            }
        )
        overlap = context_tokens & lens_tokens
        score = float(len(overlap))
        if profile.get("default_priority"):
            score += max(0.0, 1.0 - (float(profile["default_priority"]) * 0.05))
        scored.append((score, index, profile))

    scored.sort(key=lambda item: (-item[0], item[1]))
    selected = [profile for score, _, profile in scored if score > 0][:max_count]
    if len(selected) < min_count:
        for _, _, profile in scored:
            if profile not in selected:
                selected.append(profile)
            if len(selected) >= min_count:
                break
    return selected[:max_count]


def build_expert_lens_task(
    *,
    source_pack: dict[str, Any],
    lens_profile: dict[str, Any],
    prior_findings: list[dict[str, Any]] | None = None,
) -> str:
    cognitive_operator_contract = source_pack.get("cognitive_operator_contract") if isinstance(source_pack.get("cognitive_operator_contract"), dict) else {}
    safe_profile = {
        "lens_id": lens_profile.get("id"),
        "display_name": lens_profile.get("display_name"),
        "report_label": lens_profile.get("report_label"),
        "source_person_id": lens_profile.get("source_person_id"),
        "research_school": lens_profile.get("research_school"),
        "lens_summary": lens_profile.get("lens_summary"),
        "method_priors": lens_profile.get("method_priors"),
        "long_horizon_questions": lens_profile.get("long_horizon_questions"),
        "task_rubric": lens_profile.get("task_rubric"),
        "required_output_focus": lens_profile.get("required_output_focus"),
        "cognitive_operator_contract": cognitive_operator_contract,
        "evidence_ids": lens_profile.get("evidence_ids"),
        "non_attribution_rule": lens_profile.get("non_attribution_rule"),
    }
    return "\n".join(
        [
            "Use a research lens inspired by verified public work and source evidence.",
            "Do not claim to be, speak as, or impersonate the source person behind the lens.",
            "Generated hypotheses are your analysis under this research school, not statements by that person.",
            "",
            "Expert lens profile:",
            json.dumps(safe_profile, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Source evidence pack:",
            json.dumps(source_pack, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Prior cross-round findings:",
            json.dumps(prior_findings or [], ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Task:",
            "Analyze this signal through the lens rubric. Produce research inventions, not a generic summary.",
            "You must execute the cognitive_operator_contract. The output should contain a concrete research object that this lens uniquely contributes beyond the neutral baseline.",
            "Return exactly one JSON object, not Markdown outside JSON.",
            "Required shape:",
            json.dumps(
                {
                    "answer_markdown": ">=2200 characters; explain the mechanism, research opportunity, and lens-specific reasoning.",
                    "key_claims": "list of at least 5 source-grounded claims; each should include claim/evidence_ids/claim_type when possible.",
                    "research_hypotheses": "list of at least 3 falsifiable hypotheses.",
                    "experiment_ideas": "list of at least 3 concrete experiments or ablations.",
                    "method_transfer": "list of at least 3 cross-domain method-transfer candidates.",
                    "cognitive_operator_output": {
                        "operator_id": "copied from cognitive_operator_contract.operator_id",
                        "research_object": "the concrete object generated by this lens, not generic prose",
                        "operator_steps": "list of at least 3 steps this operator performs on the signal",
                        "unique_contribution": "what this lens adds that the neutral baseline likely misses",
                        "experiment_shape": "concrete experiment shape derived from the operator contract",
                        "falsification": "how this operator's hypothesis could be proven wrong",
                    },
                    "blind_spots": "list of at least 3 failure modes, contradictions, or missing evidence points.",
                    "source_urls": "list of at least 3 URLs from the evidence pack.",
                    "uncertainty": "specific uncertainty statement.",
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            ),
            "If you cannot meet a count, state the missing evidence in blind_spots rather than returning fewer fields.",
        ]
    )


def run_cross_lens_debate(
    *,
    lens_outputs: list[dict[str, Any]],
    lens_profiles: list[dict[str, Any]],
) -> dict[str, Any]:
    profile_by_id = {profile["id"]: profile for profile in lens_profiles}
    lens_ids = [output.get("lens_id") for output in lens_outputs if output.get("lens_id")]
    hypotheses = [
        str(item)
        for output in lens_outputs
        for item in output.get("research_hypotheses", [])
        if str(item).strip()
    ]
    experiments = [
        {
            "lens_id": output.get("lens_id"),
            "idea": str(item),
        }
        for output in lens_outputs
        for item in output.get("experiment_ideas", [])
        if str(item).strip()
    ]
    consensus = []
    if hypotheses:
        consensus.append("The signal should be treated as a research program candidate rather than a standalone headline.")
    if experiments:
        consensus.append("The next useful step is an executable experiment with explicit metrics and ablations.")

    disagreement = [
        {
            "axis": "architecture_vs_workflow",
            "description": "Some lenses prioritize buildable workflow loops, while others demand architectural or representation-level tests before trusting prompt-only gains.",
            "source_lens_ids": lens_ids[:4],
        }
    ]
    blind_spots = [
        {
            "risk": "The current evidence may overrepresent public commentary and underrepresent failed experiments, negative results, and internal lab constraints.",
            "source_lens_ids": lens_ids,
        }
    ]
    combined_experiments: list[dict[str, Any]] = []
    if len(experiments) >= 2:
        combined_experiments.append(
            {
                "title": "Cross-lens minimal reproduction plus ablation grid",
                "description": "Build the smallest working version, then ablate representation, memory/state, search/reflection, and evaluator feedback to identify which mechanism actually creates lift.",
                "source_lens_ids": list(dict.fromkeys([item["lens_id"] for item in experiments[:4] if item.get("lens_id")])),
                "evaluation": ["task success", "transfer under perturbation", "failure trace quality", "cost per verified insight"],
            }
        )

    return {
        "lens_ids": lens_ids,
        "lens_labels": {lens_id: profile_by_id.get(lens_id, {}).get("report_label", lens_id) for lens_id in lens_ids},
        "consensus": consensus,
        "disagreement": disagreement,
        "blind_spots": blind_spots,
        "combined_experiments": combined_experiments,
        "hypothesis_pool": hypotheses,
    }


def build_research_invention_artifact(
    *,
    source_pack: dict[str, Any],
    lens_outputs: list[dict[str, Any]],
    debate: dict[str, Any],
) -> dict[str, Any]:
    source_lens_ids = list(dict.fromkeys([output.get("lens_id") for output in lens_outputs if output.get("lens_id")]))
    source_urls = list(
        dict.fromkeys(
            [
                str(url)
                for output in lens_outputs
                for url in output.get("source_urls", [])
                if str(url).strip()
            ]
            + [str(source_pack.get("source_url") or "")]
        )
    )
    hypotheses = debate.get("hypothesis_pool") or [
        str(item)
        for output in lens_outputs
        for item in output.get("research_hypotheses", [])
        if str(item).strip()
    ]
    experiment_blueprints = debate.get("combined_experiments") or []
    if not experiment_blueprints and source_lens_ids:
        experiment_blueprints = [
            {
                "title": "Single-lens smoke test",
                "description": "Implement the smallest falsifiable experiment before expanding the research program.",
                "source_lens_ids": source_lens_ids[:1],
                "evaluation": ["task success", "failure trace"],
            }
        ]
    return {
        "source_title": source_pack.get("title"),
        "source_url": source_pack.get("source_url"),
        "research_problem": "Reframe the signal as a falsifiable research program with mechanism tests, transferable methods, and follow-up exploration tasks.",
        "novelty_gap": "The main gap is not whether the signal is interesting, but which mechanism creates the reported value and whether it transfers beyond the original context.",
        "hypotheses": hypotheses[:8],
        "experiment_blueprints": experiment_blueprints,
        "implementation_path": [
            "Assemble the evidence pack and source document chunks.",
            "Run selected expert lenses with shared context and strict non-attribution rules.",
            "Run cross-lens debate to extract consensus, conflict, blind spots, and combined experiments.",
            "Compile the best combined experiment into an executable backlog item.",
        ],
        "next_exploration_tasks": [
            {
                "task": "Backfill papers, talks, code, and lab pages connected to the strongest combined experiment.",
                "reason": "Expert lens outputs need external evidence before becoming formal report claims.",
                "source_lens_ids": source_lens_ids,
            }
        ],
        "source_urls": [url for url in source_urls if url],
        "lens_trace": {
            "source_lens_ids": source_lens_ids,
            "cross_lens_debate": debate,
        },
    }
