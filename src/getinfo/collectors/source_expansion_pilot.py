"""Opt-in single pilot. Discovery queues do not authorize subsequent broad crawling."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from bs4 import BeautifulSoup

from getinfo.application.collector_bridge import CollectorObservationBridge
from getinfo.application.research import ResearchApplication
from getinfo.collectors.person_source_discovery import link_author_paper, link_owned_paper, resolve_author_candidate
from getinfo.collectors.source_expansion import BoundedRequests, ExpansionArchive, coverage_report
from getinfo.collectors.source_expansion_inventory import ROOT, load_inventory
from getinfo.research_slice.service import stable
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now
from getinfo.workbench.ingest import public_asset_url
from getinfo.workbench.network import fetch


def _json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)+"\n")


def _access_error(error):
    text = str(error).casefold()
    for marker, status in (("robots policy unavailable", "robots_unavailable"), ("robots endpoint", "robots_unavailable"),
                           ("robots", "robots_excluded"), ("link-only", "link_only"),
                           ("http 429", "rate_limited"), ("http 403", "access_denied"),
                           ("http 401", "authentication_required"), ("budget", "budget_exhausted"),
                           ("denial", "not_attempted_after_denial")):
        if marker in text:
            return status
    return "capture_or_parse_failed"


def run_pilot(root, *, start: date, end: date, inventory=None, fetcher=fetch, dataset="grounded",
              max_requests=48, max_bytes=30_000_000, min_interval=1.5, dns_mode="system",
              replay=False, resume=False, progress=None, derived_output=None):
    root = Path(root).expanduser().resolve()
    if start > end or dataset not in {"grounded", "synthetic"}:
        raise ValueError("Valid lookback and explicit dataset required")
    protected_root = Path.home()/".local/share/getinformation"
    if root.is_relative_to(protected_root):
        raise ValueError("Pilot cannot use the live runtime directory")
    inventory = inventory or load_inventory()
    scope = {"start": start.isoformat(), "end": end.isoformat(), "timezone": "Asia/Shanghai", "dataset": dataset,
             "inventory_sha256": hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()}
    scope_path = root/"scope.json"
    if scope_path.exists():
        if not replay and not resume:
            raise ValueError("Refusing existing pilot without explicit replay/resume")
        if json.loads(scope_path.read_text()) != scope:
            raise ValueError("Replay/resume scope mismatch")
    else:
        if replay or resume or root.exists() and any(root.iterdir()):
            raise ValueError("New isolated pilot or matching existing scope required")
        root.mkdir(parents=True, exist_ok=True)
        _json(scope_path, scope)
    output = Path(derived_output).expanduser().resolve() if derived_output else root
    if output != root:
        if not (replay or resume) or output.is_relative_to(protected_root) or output.is_relative_to(root/"transport"):
            raise ValueError("Separate derived output requires explicit replay/resume and isolated storage")
        if output.exists() and any(output.iterdir()):
            if not (output/"scope.json").exists() or json.loads((output/"scope.json").read_text()) != scope:
                raise ValueError("Derived output scope mismatch")
        else:
            output.mkdir(parents=True, exist_ok=True)
            _json(output/"scope.json", scope)
    client = BoundedRequests(root/"transport", fetcher=fetcher, max_requests=max_requests,
                             max_bytes=max_bytes, min_interval=min_interval, dns_mode=dns_mode, replay=replay)
    def clock():
        return max([client.receipt["started_at"]]+[r["captured_at"] for r in client.receipt["requests"].values()])
    archive = ExpansionArchive(output, dataset=dataset, clock=clock)
    sources, seen_sources, captures, discoveries, profiles, identity_matches, paper_links = [], set(), {}, {}, [], [], []

    def capture(source):
        source = dict(source)
        if source["id"] not in seen_sources:
            sources.append(source); seen_sources.add(source["id"])
        try:
            response = client.get(source["url"], max_bytes=5_000_000)
            result = archive.store(source, response, captured_at=client.captured_at(source["url"]))
            captures[source["id"]] = result
            for row in result["discovered_sources"]:
                key = canonicalize_url(row["url"])
                candidate = discoveries.setdefault(key, {**row, "discovered_from": [], "automatic_capture": False})
                if source["id"] not in candidate["discovered_from"]:
                    candidate["discovered_from"].append(source["id"])
                ref = {"source_id": source["id"], "version_id": result["version_id"], "document_id": result["document_id"],
                       "content_sha256": result["content_sha256"], "record_locator": row.get("record_locator"),
                       "identity_evidence": row.get("identity_evidence")}
                if ref not in candidate.setdefault("source_observations", []):
                    candidate["source_observations"].append(ref)
            if progress:
                progress({"source_id": source["id"], "status": "usable", "items": result["item_count"]})
            return result
        except Exception as error:
            saved = client.receipt["requests"].get(source["url"], {})
            observed = saved.get("captured_at") or client.receipt["access_outcomes"].get(source["url"], {}).get("captured_at") or client.receipt["started_at"]
            archive.failure(source, _access_error(error), str(error), captured_at=observed)
            if progress:
                progress({"source_id": source["id"], "status": _access_error(error), "detail": str(error)})
            return None

    try:
        # Prefer a pinned Cookbook catalogue when the same pilot obtained a git revision.
        organization_sources = inventory["organization"]["sources"]
        ordered = sorted(organization_sources, key=lambda source: source["id"] == "src_openai_cookbook")
        for source in ordered:
            if source["id"] == "src_openai_cookbook":
                commits = [row for row in archive.observations() if row["source_id"] == "src_openai_cookbook_commits"]
                if commits and commits[0]["item"].get("commit_sha"):
                    sha = commits[0]["item"]["commit_sha"]
                    source = {**source, "url": f"https://raw.githubusercontent.com/openai/openai-cookbook/{sha}/registry.yaml", "git_revision": sha}
            capture(source)

        youtube = captures.get("src_openai_youtube_metadata", {}).get("youtube_channel")
        if youtube:
            capture({"id": "src_openai_youtube_feed", "url": "https://www.youtube.com/feeds/videos.xml?channel_id="+youtube["channel_id"],
                     "adapter": "youtube_feed", "classification": "people_talks", "entity_id": "org_openai",
                     "statement_role": "official_organization_statement", "lifecycle_status": "candidate"})

        # Only this small pre-approved article follow-up is fetched; other discoveries stay queued.
        followed = 0
        for candidate in list(discoveries.values()):
            if followed >= inventory["discovery"]["max_followed_articles"]:
                break
            parts = urlsplit(candidate["url"])
            if parts.hostname != "developers.openai.com" or not parts.path.startswith("/blog/"):
                continue
            capture({"id": stable("src_developer_article", candidate["url"]), "url": candidate["url"],
                     "adapter": "article", "classification": "engineering", "entity_id": "org_openai",
                     "statement_role": "official_organization_statement", "lifecycle_status": "candidate"})
            followed += 1

        for person in inventory["people"]:
            homepage_source = {"id": "src_person_homepage_"+person["key"], "url": person["homepage"],
                               "name": person["name"], "adapter": "person_homepage", "entity_id": person["entity_id"],
                               "classification": "people_talks", "statement_role": "researcher_personal_statement"}
            result = capture(homepage_source)
            if not result:
                profiles.append({"display_name": person["name"], "entity_id": person["entity_id"], "homepage_url": person["homepage"],
                                 "access_status": "no_usable_homepage", "activity_state": "unknown_access_blocked", "profiles": []})
                continue
            profile = result["person_discovery"]
            profile["source_version_ref"] = {"version_id": result["version_id"], "content_sha256": result["content_sha256"], "document_id": result["document_id"]}
            profiles.append(profile)
            maximum = inventory["discovery"]["max_author_candidates_per_provider"]
            for provider, base, adapter in (
                ("openalex", "https://api.openalex.org/authors?"+urlencode({"search": person["name"], "per_page": maximum}), "openalex_authors"),
                ("semantic", "https://api.semanticscholar.org/graph/v1/author/search?"+urlencode({"query": person["name"], "limit": maximum, "fields": "authorId,name,url,externalIds"}), "semantic_authors"),
            ):
                author_result = capture({"id": "src_"+provider+"_author_"+person["key"], "url": base, "adapter": adapter,
                                         "entity_id": None, "classification": "research", "statement_role": "third_party_bibliographic_metadata"})
                if author_result:
                    for candidate in author_result["author_candidates"]:
                        match = resolve_author_candidate(candidate, profile)
                        match["provider_source_version"] = author_result["version_id"]
                        identity_matches.append(match)

            # Bootstrap author identity from ONE exact homepage-owned work, not a name search.
            if profile["owned_works"]:
                work = profile["owned_works"][0]
                ids = work["identifiers"]
                paper_key = "ARXIV:"+ids["arxiv"] if "arxiv" in ids else "DOI:"+ids["doi"]
                url = "https://api.semanticscholar.org/graph/v1/paper/"+paper_key+"?"+urlencode({
                    "fields": "paperId,title,authors,externalIds,publicationDate,url,abstract"})
                title_hint = work["context"].split(person["name"], 1)[0].strip().rstrip(".")
                providers = [
                    ("semantic", url, "semantic_paper"),
                    ("openalex", "https://api.openalex.org/works?"+urlencode({"search": title_hint[:300], "per_page": 3}), "openalex_works")]
                for provider, paper_url, adapter in providers:
                    paper_result = capture({"id": "src_owned_paper_"+("openalex_" if provider == "openalex" else "")+person["key"],
                        "url": paper_url, "adapter": adapter, "entity_id": None, "classification": "research",
                        "statement_role": "third_party_bibliographic_metadata"})
                    if not paper_result:
                        continue
                    observations = [row for row in archive.observations() if row["capture_id"] == paper_result["id"]]
                    linked = False
                    for observation in observations:
                        match = link_owned_paper(profile, observation["item"])
                        match.update(observation_id=observation["id"], paper_source_version=paper_result["version_id"],
                                     published_at=observation["item"]["published_at"], paper_title=observation["item"]["title"],
                                     purpose="historical_identity_anchor_not_recent_news", provider=provider)
                        paper_links.append(match)
                        if match["identity_state"] == "supported":
                            linked = True
                            archive.service.journal.append("collector_entity_binding", observation["id"], match)
                            if provider == "semantic":
                                author_url = "https://api.semanticscholar.org/graph/v1/author/"+str(match["author_id"])+"/papers?"+urlencode({
                                    "fields": "paperId,title,authors,externalIds,publicationDate,url", "limit": inventory["discovery"]["max_papers_per_author"]})
                            else:
                                author_url = "https://api.openalex.org/works?"+urlencode({
                                    "filter": f"authorships.author.id:{match['author_id']},from_publication_date:{start.isoformat()},to_publication_date:{end.isoformat()}",
                                    "sort": "publication_date:desc", "per_page": inventory["discovery"]["max_papers_per_author"]})
                            recent = capture({"id": "src_author_papers_"+provider+"_"+person["key"], "url": author_url,
                                              "adapter": "semantic_papers" if provider == "semantic" else "openalex_works",
                                              "entity_id": None, "classification": "research", "statement_role": "third_party_bibliographic_metadata"})
                            if recent:
                                for row in archive.observations():
                                    if row["capture_id"] != recent["id"]:
                                        continue
                                    exact = [author for author in row["item"]["authors"] if str(author.get("author_id")) == str(match["author_id"])]
                                    if len(exact) != 1:
                                        continue
                                    binding = {**link_author_paper(profile, row["item"], match["author_id"]), "observation_id": row["id"],
                                               "identity_anchor_observation": observation["id"], "paper_source_version": recent["version_id"],
                                               "published_at": row["item"]["published_at"], "paper_title": row["item"]["title"],
                                               "provider": provider, "purpose": "exact_author_lookback_paper", "employment_assertions": []}
                                    paper_links.append(binding)
                                    kind = "collector_entity_binding" if binding["identity_state"] == "supported" else "collector_author_candidate"
                                    archive.service.journal.append(kind, row["id"], binding)
                            break
                    if linked:
                        break

            # Public author-provided feeds are discovered from exact alternate-link markup.
            raw = archive.service.documents.read_original_bytes(result["version_id"])
            soup = BeautifulSoup(raw, "html.parser")
            feed_link = next((link for link in soup.select("link[rel=alternate][href]") if link.get("type") in
                              {"application/rss+xml", "application/atom+xml"}), None)
            if feed_link:
                feed_url = public_asset_url(person["homepage"], feed_link["href"])
                if feed_url:
                    capture({"id": "src_person_feed_"+person["key"], "url": feed_url, "adapter": "feed", "entity_id": person["entity_id"],
                             "classification": "people_talks", "statement_role": "researcher_personal_statement"})

        candidates = []
        if dataset == "grounded":
            packet = json.loads((ROOT/"docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json").read_text())
            model = packet["datasets"]["grounded"]["models"]
            allowed = {}
            for person in inventory["people"]:
                entity = person["entity_id"]
                if entity not in model["entities"] or "src_person_homepage_"+person["key"] not in captures:
                    continue
                snapshot = model["entities"][entity]
                for refs in snapshot["provenance"].values():
                    for ref in refs:
                        record = model["provenanceRecords"][ref["record"]]
                        archive.service.journal.append("source_record", ref["record"], record)
                archive.service.journal.append("snapshot", entity, snapshot)
                allowed[entity] = [person["homepage"]]
            app = ResearchApplication(archive.service, as_of=clock())
            baseline = app.canonical_state()
            if allowed:
                bridge = CollectorObservationBridge(app, allowed, allow_identity_candidates=True)
                for person in inventory["people"]:
                    if person["entity_id"] not in allowed:
                        continue
                    homepage = captures["src_person_homepage_"+person["key"]]
                    observation = bridge.observe(person["entity_id"], homepage["version_id"], "pilot_"+person["key"])
                    candidates.append(bridge.candidate_signal(observation["id"], title="Review newly collected public homepage: "+person["name"]))
            if app.canonical_state() != baseline:
                raise RuntimeError("Collector changed canonical facts or verified Signals")

        events = archive.events(start=start, end=end)
        as_of = clock()
        coverage = coverage_report(sources, archive, as_of=as_of)
        bindings = archive.service.journal.records("collector_entity_binding")
        successful = archive.service.journal.records("collector_capture")
        failures = archive.service.journal.records("collector_failure")
        data = {"dataset_class": dataset, "scope": scope, "events": events, "source_coverage": coverage,
                "person_source_discovery": profiles, "author_identity_candidates": identity_matches, "paper_identity_links": paper_links,
                "entity_bindings": bindings, "discovery_queue": sorted(discoveries.values(), key=lambda row: row["url"]),
                "document_versions": archive.document_versions(), "candidate_signals": candidates,
                "provenance_records": archive.service.journal.records("source_record"),
                "successful_captures": successful, "failed_captures": failures, "automatic_scheduling": False,
                "canonical_facts_modified": False, "new_verified_signals": 0, "model_tools_changed": False}
        run = {"network_requests_this_invocation": client.receipt["network_fetches_this_invocation"],
               "network_requests_total": client.receipt["network_requests_total"],
               "received_bytes_total": client.receipt["received_bytes_total"],
               "received_bytes_this_invocation": client.bytes_received, "request_budget": max_requests,
               "byte_budget": max_bytes, "nested_dns_requests_counted": False, "dns_mode": dns_mode,
               "cash_api_cost_estimate_usd": 0, "paid_api_calls": False, "credentials_used": False,
               "models_called": False, "cloud_resources_created": False, "replay": replay}
        result = {"data": data, "run": run}
        _json(output/"manifest.json", result)
        _json(output/"coverage.json", coverage)
        _json(output/"discovery-queue.json", data["discovery_queue"])
        _json(output/"person-profiles.json", profiles)
        client.requests.checkpoint()
        return result
    finally:
        archive.close()
