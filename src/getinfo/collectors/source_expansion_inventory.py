"""Inactive manual inventory overlay; the existing source registry is read-only."""
import json
from pathlib import Path

import yaml

from getinfo.workbench.ingest import public_asset_url

ROOT = Path(__file__).resolve().parents[3]


def load_inventory(path=None, registry_path=None):
    inventory = json.loads(Path(path or ROOT/"config/collector-source-expansion-v0.2.json").read_text())
    registered = {row["id"]: row for row in yaml.safe_load(Path(registry_path or ROOT/"config/sources-registry.yaml").read_text())["sources"]}
    people = {row["id"] for row in yaml.safe_load((ROOT/"config/people-registry.yaml").read_text())["people"]}
    if inventory.get("automatic_scheduling") is not False:
        raise ValueError("Inventory must remain manual-only")
    seen = set()
    for source in inventory["organization"]["sources"]:
        if source["id"] in seen or not public_asset_url(source["url"], source["url"]):
            raise ValueError("Unique public source inventory required")
        seen.add(source["id"])
        existing = source.get("registered_source_id")
        if existing and existing not in registered:
            raise ValueError("Cannot invent registered source identity")
        source.update(entity_id=inventory["organization"]["id"], statement_role="official_organization_statement",
                      lifecycle_status="candidate", automatic_capture=False,
                      registered_status=registered[existing]["status"] if existing else None)
    for person in inventory["people"]:
        if person["entity_id"] is not None and person["entity_id"] not in people:
            raise ValueError("Cannot invent an existing roster entity ID")
        if not public_asset_url(person["homepage"], person["homepage"]):
            raise ValueError("Public verified homepage required")
    return inventory
