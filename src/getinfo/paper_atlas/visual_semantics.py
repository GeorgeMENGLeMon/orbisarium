"""Shared semantic contracts for portable Paper Atlas views."""

from __future__ import annotations

from types import MappingProxyType
from typing import Literal, get_args
from urllib.parse import parse_qs, quote, unquote, urlparse

from getinfo.paper_atlas.models import PaperRelation


PaperAtlasView = Literal[
    "lineage",
    "landscape",
    "timeline",
    "method_anatomy",
    "comparison",
    "people_labs",
    "experiment_path",
    "opportunity",
]

VIEW_RELATIONS: dict[str, frozenset[str] | None] = {
    "lineage": frozenset(
        {
            "cites",
            "extends",
            "author_stated_follow_up",
            "method_dependency",
            "negative_result",
            "replicates",
        }
    ),
    "landscape": None,
    "timeline": frozenset(
        {
            "bibliographic_coupling",
            "author_stated_follow_up",
            "benchmark_disagreement",
            "cites",
            "co_citation",
            "compares_to",
            "extends",
            "negative_result",
            "semantic_neighbor",
        }
    ),
    "method_anatomy": frozenset(
        {
            "implements",
            "method_component_overlap",
            "uses_benchmark",
            "uses_dataset",
            "uses_method",
        }
    ),
    "comparison": frozenset(
        {
            "bibliographic_coupling",
            "benchmark_disagreement",
            "benchmark_overlap",
            "cites",
            "co_citation",
            "compares_to",
            "contradicts",
            "dataset_overlap",
            "method_component_overlap",
            "negative_result",
            "replicates",
            "semantic_neighbor",
        }
    ),
    "people_labs": frozenset({"same_lab", "shared_author"}),
    "experiment_path": frozenset(
        {
            "implements",
            "possible_method_transfer",
            "uses_benchmark",
            "uses_dataset",
            "uses_method",
        }
    ),
    "opportunity": frozenset({"possible_method_transfer"}),
}

STROKE_STYLE = {
    "fact": "solid",
    "computed_relation": "dashed",
    "hypothesis": "dotted",
}


def _relation_view_owners() -> dict[str, tuple[str, ...]]:
    relations = set(get_args(PaperRelation))
    owners = {
        relation: tuple(
            sorted(
                view
                for view, owned in VIEW_RELATIONS.items()
                if owned is None or relation in owned
            )
        )
        for relation in relations
    }
    missing_specialized = sorted(
        relation
        for relation, views in owners.items()
        if not set(views).difference({"landscape"})
    )
    configured = {
        relation
        for owned in VIEW_RELATIONS.values()
        if owned is not None
        for relation in owned
    }
    unknown = sorted(configured - relations)
    if missing_specialized or unknown:
        raise RuntimeError(
            "Paper Atlas relation projection registry is incomplete: "
            f"missing={missing_specialized}, unknown={unknown}"
        )
    return owners


RELATION_VIEW_OWNERS = MappingProxyType(_relation_view_owners())


def evidence_anchor(evidence_id: str) -> str:
    """Return the portable local target for one repository evidence identifier."""

    return f"#evidence-{quote(evidence_id, safe='')}"


def validate_evidence_links(
    evidence_ids: tuple[str, ...],
    evidence_links: tuple[str, ...],
) -> None:
    if not evidence_ids:
        raise ValueError("visual records require evidence IDs")
    if evidence_ids != tuple(sorted(set(evidence_ids))):
        raise ValueError("evidence IDs must be sorted and de-duplicated")
    if len(evidence_links) != len(evidence_ids):
        raise ValueError("evidence links must have exact evidence ID parity")
    expected = tuple(evidence_anchor(item) for item in evidence_ids)
    for evidence_id, link, expected_link in zip(
        evidence_ids, evidence_links, expected, strict=True
    ):
        if link == expected_link:
            continue
        parsed = urlparse(link)
        decoded_path_id = unquote(parsed.path.rstrip("/").rsplit("/", 1)[-1])
        decoded_fragment = unquote(parsed.fragment)
        query_values = {
            unquote(value)
            for values in parse_qs(parsed.query).values()
            for value in values
        }
        valid_external_identity = evidence_id in {
            decoded_path_id,
            decoded_fragment,
            *query_values,
        } or f"evidence-{evidence_id}" in {
            decoded_path_id,
            decoded_fragment,
            *query_values,
        }
        if (
            parsed.scheme in {"http", "https"}
            and parsed.netloc
            and valid_external_identity
        ):
            continue
        raise ValueError(
            f"evidence links must match canonical anchors or identify "
            f"their evidence record: {evidence_id}"
        )


__all__ = [
    "PaperAtlasView",
    "RELATION_VIEW_OWNERS",
    "STROKE_STYLE",
    "VIEW_RELATIONS",
    "evidence_anchor",
    "validate_evidence_links",
]
