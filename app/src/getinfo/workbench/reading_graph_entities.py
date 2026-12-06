"""Entity coverage in the portable reading edition, backed by local passages."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EditionEntity:
    id: str
    kind: str
    name: str
    description: str
    relation: str
    label: str
    # Source key, required title fragment and verbatim passage. First passage grounds the edge.
    passages: tuple[tuple[str, str, str], ...]


ENTITIES = (
    EditionEntity(
        "technology_codex", "technology", "Codex",
        "值班案例中的调查工具。工程师结合错误日志、延迟和部署差异，提出可以检验的故障假设。",
        "covers", "收录工具案例",
        (("openai", "Codex", "gathers recent error logs, latency metrics, and deployment diffs "
          "to produce testable hypotheses"),),
    ),
    EditionEntity(
        "concept_change_approval", "concept", "人工变更审批",
        "在高影响的生产变更中，人工审批决定是否放行写操作或回滚。工具可以先提出缓解方案。",
        "covers", "收录审批准则",
        (("openai", "Codex", "a human approver should be the gatekeeper and authorize the solution "
          "before any write command or rollback executes"),),
    ),
    EditionEntity(
        "concept_recovery_verification", "concept", "恢复信号核验",
        "修复上线后，用错误率、饱和度和部署健康状态复查服务是否恢复，再决定能否关闭事故。",
        "covers", "收录核验步骤",
        (("openai", "Codex", "verify recovery signals across the same sources—error rates, "
          "saturation dashboards, and deployment health"),),
    ),
    EditionEntity(
        "technology_azure_cobalt_200", "technology", "Azure Cobalt 200",
        "Azure 的 Arm 虚拟机。公告列出的适用场景包括云原生服务、Web 后端和 Agent 执行流水线。",
        "discusses", "介绍虚拟机",
        (("azure", "Cobalt 200", "Azure Cobalt 200 Arm-based virtual machines designed "
          "for cloud-native services, web backends, and emerging agent execution pipelines"),),
    ),
    EditionEntity(
        "technology_workspace_models", "technology", "Workspace Models",
        "机器人记忆模型。训练阶段把离线轨迹中的场景图摘要压缩为循环状态，部署时通过更新状态跟踪环境。",
        "discusses", "论文提出",
        (("paper", "Workspace Models", "Workspace Models distills scene-graph summaries from offline "
          "visual trajectories into a compact recurrent latent state executed during deployment"),
         ("mit", "memory", "[Workspace Models](https://arxiv.org/abs/2609.20820)")),
    ),
)


def edition_entity_graph(items_by_key, publisher_ids):
    """Project only passages still unique in the exact current reading version."""
    nodes = {}
    edges = []
    for entity in ENTITIES:
        primary = items_by_key.get(entity.passages[0][0])
        if not primary:
            continue
        source = publisher_ids.get(primary["publisher"]) if entity.relation == "covers" else primary["id"]
        if not source:
            continue
        citations = []
        for index, (key, title_fragment, quote) in enumerate(entity.passages):
            item = items_by_key.get(key)
            sections = item["sections"] if item and title_fragment in item["title"] else []
            matches = [s for s in sections if quote in s["body"]]
            if len(matches) != 1 or matches[0]["body"].count(quote) != 1:
                if index == 0:
                    break  # The definition also relies on this primary passage.
                continue
            citations.append(dict(itemId=item["id"], versionId=item["versionId"], sectionId=matches[0]["id"],
                                  quote=quote, label=item["title"]))
        if not citations:
            continue
        nodes[entity.id] = dict(id=entity.id, kind=entity.kind, label=entity.name,
                                subtitle=entity.description, url=primary["url"], citations=citations)
        edges.append({
            "id": f"coverage:{source}:{entity.id}", "source": source, "target": entity.id,
            "kind": entity.relation, "epistemic": "supported", "perspectives": ["evidence", "knowledge"],
            "label": entity.label, "note": f"依据《{primary['title']}》的本地阅读版本。",
            "citation": citations[0],
        })
    return nodes, edges
