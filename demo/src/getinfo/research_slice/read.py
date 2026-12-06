from __future__ import annotations

import copy
from collections import deque

from getinfo.research_slice.assertions import assertion_view, bounds, date, instant, key, latest, temporal_status

CONTRACT = "ui-read.v0.1"


class ReadModels:
    def __init__(self, service, *, freshness_days=30):
        self.service, self.journal = service, service.journal
        self.freshness_days = freshness_days

    def assertions(self, as_of):
        cutoff = instant(as_of)
        values = [assertion_view(a, as_of, freshness_days=self.freshness_days)
                  for a in self.journal.records("assertion")
                  if a["recordedAt"] is None or bounds(a["recordedAt"])[1] <= cutoff]
        heads = {key(a) for a in latest(values, as_of)}
        for value in values:
            if key(value) not in heads:
                value["freshness"] = "historical"
        return values

    def _supports(self, assertion, evidence):
        target = {"id": assertion["id"], "revision": assertion["revision"],
                  "kind": "hypothesis" if assertion["epistemicCategory"] == "research_hypothesis" else "assertion"}
        return any(any(u["target"] == target and u["polarity"] == "supports" and u["scope"]
                       for u in evidence[eid]["uses"]) for eid in assertion["evidenceIds"])

    def snapshot(self, entity_id, as_of):
        value = self.service.snapshot_seed(entity_id)
        facts = latest(self.assertions(as_of), as_of)
        evidence = {e["id"]: e for e in self.evidence()}
        eligible = [a for a in facts if a["subject"] == value["ref"] and a["epistemicCategory"] == "factual"
                    and a["revisionAction"] != "retraction" and a["verification"]["state"] == "supported"
                    and value["identityState"] == "resolved" and self._supports(a, evidence)
                    and (a["object"]["kind"] != "reference" or self.service.snapshot_seed(a["object"]["ref"]["id"])["identityState"] == "resolved")
                    and temporal_status(a, as_of, freshness_days=self.freshness_days) in {"current", "atemporal"}]
        value["currentFactRefs"] = [{"id": a["id"], "revision": a["revision"]} for a in eligible]
        value["asOf"] = date(as_of)
        value["freshness"] = "recent_observation" if any(a["freshness"] == "recent_observation" for a in eligible) else "unknown"
        value["historyAvailable"] = any(a["subject"] == value["ref"] and (a["revision"] > 1 or a["freshness"] == "historical") for a in self.assertions(as_of))
        tracked = self.journal.get("tracked", entity_id)
        value["tracking"] = tracked["state"] if tracked else value["tracking"]
        if not eligible and value["ref"]["kind"] == "person":
            value["gaps"].append({"code": "current_facts_unconfirmed", "detail": "Unknown end dates or old observations do not establish current appointments"})
        return value

    def relations(self, as_of, *, include_history=False):
        assertions = self.assertions(as_of)
        if not include_history:
            assertions = latest(assertions, as_of)
        result = []
        for a in assertions:
            if a["object"]["kind"] != "reference":
                continue
            result.append({"id": f'relation_{a["id"]}_r{a["revision"]}', "assertion": {"id": a["id"], "revision": a["revision"]},
                           "from": a["subject"], "to": a["object"]["ref"], "meaning": a["predicate"],
                           "label": a["predicate"].replace("_", " "), "epistemicCategory": a["epistemicCategory"],
                           "verification": a["verification"], "explanation": a["verification"]["rationale"], "evidenceIds": a["evidenceIds"],
                           "origin": a["origin"], "provenance": a["provenance"]})
        return result

    def signals(self):
        return self.journal.records("signal")

    def question(self, question_id):
        value = self.journal.get("question", question_id)
        if value is None:
            raise ValueError("unknown question")
        revisions = [r for r in self.journal.records("question_revision") if r["questionId"] == question_id]
        value["currentRevision"] = max(r["revision"] for r in revisions)
        value["revisionIds"] = [f'{question_id}@{r["revision"]}' for r in sorted(revisions, key=lambda r: r["revision"])]
        value["candidateAnswerRefs"] = [{"id": a["id"], "revision": a["revision"]} for a in self.answers()
                                         if a["question"] == {"id": question_id, "revision": value["currentRevision"]}]
        return value

    def thread(self, thread_id):
        value = self.journal.get("thread", thread_id)
        if value is None:
            raise ValueError("unknown thread")
        value["dossierId"] = thread_id
        value["questionIds"] = [q["id"] for q in self.journal.records("question") if thread_id in q["threadIds"]]
        value["signalIds"] = [s["id"] for s in self.signals() if thread_id in s["threadIds"]]
        value["gaps"] = [g for g in value["gaps"] if g["code"] != "not_persisted"]
        return value

    def answers(self):
        return self.journal.records("answer")

    def evidence(self):
        values = self.journal.records("evidence")
        for e in values:
            for item in self.journal.records("evidence_use"):
                if item["evidenceId"] == e["id"] and item["use"] not in e["uses"]:
                    e["uses"].append(item["use"])
        return values

    def _text(self, references):
        texts = []
        for source in references:
            record = self.journal.get("source_record", source["record"])
            if not record:
                continue
            value = record["fields"]
            try:
                for part in source["path"].lstrip("/").split("/") if source["path"] else []:
                    part = part.replace("~1", "/").replace("~0", "~")
                    value = value[int(part)] if isinstance(value, list) else value[part]
            except (KeyError, IndexError, TypeError):
                continue
            texts.append(str(value))
        return "\n".join(texts)

    def search(self, query, as_of, *, intent="library", limit=20):
        if intent not in {"graph_find", "library", "global"} or not query.strip() or not 1 <= limit <= 100:
            raise ValueError("invalid search intent/query/limit")
        term = query.strip().casefold()
        groups = {g: [] for g in ("matches", "related", "mentioned_in")}
        issues = []
        seen = set()
        for s in self.journal.records("snapshot"):
            name, ref = s["displayName"], s["ref"]
            if intent == "graph_find" and ref["kind"] in {"document", "signal"}:
                continue
            aliases = [a for a in s["aliases"] if a.casefold() == term]
            if term not in name.casefold() and not aliases:
                continue
            folded_exact, exact = name.casefold() == term, name == query.strip()
            prefix = name.casefold().startswith(term)
            field = "aliases" if aliases and not exact else "displayName"
            item = {"id": "match_" + ref["id"], "group": "matches", "object": ref, "label": name,
                    "matchReason": "Exact canonical name" if exact else "Case-insensitive canonical name; preserve object type" if folded_exact else "Documented alias" if aliases else "Title/name prefix" if prefix else "Title/name contains query",
                    "matchedField": field, "matchKind": "exact" if folded_exact else "alias" if aliases else "prefix" if prefix else "partial",
                    "rankTier": 0 if exact else 1 if aliases else 2 if folded_exact else 3 if prefix else 4,
                    "sourceRefs": s["provenance"].get("/displayName", []), "snippet": None,
                    "action": {"type": "recenter" if intent == "graph_find" else "open_document" if ref["kind"] == "document" else "open_object", "target": ref, "href": s["canonicalUrl"]},
                    "origin": s["origin"], "provenance": s["provenance"]}
            groups["matches"].append(item)
            seen.add(ref["id"])
        collisions = [i for i in groups["matches"] if i["label"].casefold() == term]
        if len(collisions) > 1:
            issues.append({"code": "case_type_collision", "detail": "Distinct identities match the same spelling: " +
                           ", ".join(i["label"] + " (" + i["object"]["kind"] + ")" for i in collisions) +
                           ". Exact spelling sorts first; objects are not merged."})
        for entry in self.journal.records("search_entry"):
            text = self._text(entry["sourceRefs"])
            if term not in text.casefold() or entry["object"]["id"] in seen:
                continue
            if intent == "graph_find" and entry["group"] == "mentioned_in":
                continue
            item = copy.deepcopy(entry)
            if intent == "graph_find":
                item["action"] = {"type": "recenter", "target": item["object"], "href": None}
            if item["snippet"] is not None:
                # Keep the audited snippet and locator, not a generated summary.
                if term not in item["snippet"]["text"].casefold():
                    offset = text.casefold().index(term)
                    item["snippet"] = {"text": text[max(0, offset - 50):offset + 180], "sourceRefs": item["sourceRefs"]}
            groups[entry["group"]].append(item)
            seen.add(item["object"]["id"])
        result = {}
        for group, values in groups.items():
            values.sort(key=lambda i: (i["rankTier"], i["label"].casefold(), i["object"]["id"]))
            result[group] = {"items": values[:limit], "total": len(values), "cursor": None,
                             "truncated": len(values) > limit, "issues": []}
        return {"contractVersion": CONTRACT, "id": "local-search", "query": query, "intent": intent,
                "scope": "Local imported " + self.journal.dataset + " journal only", "asOf": date(as_of), "groups": result, "issues": issues}

    def neighborhood(self, center_id, as_of, *, include_history=False, include_candidates=False,
                     include_hypotheses=False, max_hops=1, node_limit=20):
        if not 1 <= max_hops <= 3 or not 1 <= node_limit <= 100:
            raise ValueError("invalid bounded neighborhood query")
        center = self.service.snapshot_seed(center_id)["ref"]
        facts = {key(a): a for a in self.assertions(as_of)}
        current_keys = {key(a) for a in latest(list(facts.values()), as_of)}
        def status(edge):
            if key(edge["assertion"]) not in current_keys:
                return "historical"
            return temporal_status(facts[key(edge["assertion"])], as_of, freshness_days=self.freshness_days)
        evidence = {e["id"]: e for e in self.evidence()}
        edges, excluded_edges = [], []
        for edge in self.relations(as_of, include_history=include_history):
            a = facts[key(edge["assertion"])]
            temporal = status(edge)
            identity_ok = all(obj == center or self.service.snapshot_seed(obj["id"])["identityState"] == "resolved" for obj in (edge["from"], edge["to"]))
            hypothesis = edge["epistemicCategory"] == "research_hypothesis"
            supported = edge["verification"]["state"] == "supported" and self._supports(a, evidence)
            eligible = (identity_ok or include_candidates) and (
                include_hypotheses if hypothesis else supported or include_candidates)
            eligible = eligible and (include_history or temporal not in {"historical", "unknown"})
            if eligible:
                edges.append(edge)
            else:
                excluded_edges.append(edge)
        distances, queue = {center_id: 0}, deque([center_id])
        truncated = False
        while queue:
            node = queue.popleft()
            if distances[node] >= max_hops:
                continue
            for edge in sorted(edges, key=lambda e: e["id"]):
                endpoints = [edge["from"]["id"], edge["to"]["id"]]
                if node not in endpoints:
                    continue
                other = endpoints[1] if endpoints[0] == node else endpoints[0]
                if other not in distances:
                    if len(distances) == node_limit:
                        truncated = True
                        continue
                    distances[other] = distances[node] + 1
                    queue.append(other)
        edges = [e for e in edges if e["from"]["id"] in distances and e["to"]["id"] in distances]
        nodes = []
        for id_, hop in distances.items():
            obj = self.service.snapshot_seed(id_)["ref"]
            contexts = []
            memberships = set()
            for edge in edges:
                if obj not in (edge["from"], edge["to"]):
                    continue
                temporal = status(edge)
                group = ("history" if temporal == "historical" else "core" if id_ == center_id or obj["kind"] in {"work", "concept"}
                         else "network" if obj["kind"] == "person" else "context")
                memberships.add(group)
                contexts.append({"relationId": edge["id"], "assertion": edge["assertion"],
                                 "epistemicCategory": edge["epistemicCategory"], "evidenceIds": edge["evidenceIds"],
                                 "verification": edge["verification"], "temporalStatus": temporal})
            if id_ == center_id:
                memberships.add("core")
            ordered = [g for g in ("core", "network", "context", "history") if g in memberships]
            nodes.append({"object": obj, "primaryGroup": ordered[0], "memberships": ordered, "hopCount": hop,
                          "inclusionReason": "Selected center" if id_ == center_id else "Included by declared relation and query policy; inspect each relation context",
                          "relationContext": contexts})
        return {"contractVersion": CONTRACT, "id": "local-neighborhood", "center": center,
                "query": {"maxHops": max_hops, "nodeLimit": node_limit, "includeIdentityCandidates": include_candidates,
                          "includeHistory": include_history, "includeHypotheses": include_hypotheses, "includeMentions": False},
                "nodes": nodes, "relationIds": [e["id"] for e in edges],
                "excluded": [{"reason": "Weak identity/evidence, unknown applicability, history or hypothesis excluded by declared policy",
                              "count": sum(any(obj["id"] in distances for obj in (e["from"], e["to"])) for e in excluded_edges)}],
                "truncated": truncated, "cursor": None, "issues": []}
