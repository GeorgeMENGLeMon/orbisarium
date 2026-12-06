from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
ATLAS = ROOT / "docs/research/source-atlas"
CATALOG = ATLAS / "catalog.jsonl"
EXPECTED_DEEP = {
    "researcher": 15,
    "neo_lab": 8,
    "big_lab_team": 5,
    "university_group": 8,
    "independent_entry": 4,
}
SHARED_IDENTITY_PAGES = {
    "https://ai.stanford.edu/faculty/",
    "https://dlab.epfl.ch/",
    "https://haozhang.ai/",
    "https://keg.cs.tsinghua.edu.cn/jietang/",
    "https://research.nvidia.com/labs/dair/",
}


def _rows() -> list[dict]:
    return [json.loads(line) for line in CATALOG.read_text().splitlines() if line.strip()]


def _seed_urls(value: object) -> set[str]:
    if isinstance(value, dict):
        urls = {str(seed["url"]) for seed in value.get("seed_sources", []) if seed.get("url")}
        for child in value.values():
            urls.update(_seed_urls(child))
        return urls
    if isinstance(value, list):
        return set().union(*(_seed_urls(child) for child in value))
    return set()


def _normalized_url(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").casefold().removeprefix("www.")
    return f"{host}{parsed.path.rstrip('/')}{'?' + parsed.query if parsed.query else ''}"


def test_source_atlas_counts_and_identity_boundaries() -> None:
    rows = _rows()
    assert len(rows) == 100
    assert Counter(row["status"] for row in rows) == {
        "deep_reviewed": 40,
        "candidate": 60,
    }
    assert Counter(row["kind"] for row in rows if row["status"] == "deep_reviewed") == EXPECTED_DEEP
    assert len({row["id"] for row in rows}) == len(rows)
    assert len({row["name"].casefold() for row in rows}) == len(rows)

    shared: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        assert re.fullmatch(r"atlas_[a-z0-9_]+", row["id"])
        assert row["auto_capture"] == "unverified"
        assert row["activity"]["automation_access"] == "not_tested"
        assert row["independent_validation_status"] == "not_established"
        assert row["identity_url"].startswith("https://")
        assert row["why"] and row["discovery_path"] and row["open_questions"]
        assert row["checked_on"] == "2026-09-24"
        shared[row["identity_url"]].append(row["id"])

    assert {url for url, ids in shared.items() if len(ids) > 1} == SHARED_IDENTITY_PAGES


def test_source_atlas_does_not_duplicate_exact_existing_names_or_seed_urls() -> None:
    people = json.loads((ROOT / "config/people-registry.yaml").read_text())["people"]
    universe = json.loads((ROOT / "config/source-universe.yaml").read_text())
    existing_names = {person["display_name"].casefold() for person in people}
    existing_urls = {_normalized_url(url) for url in _seed_urls(universe)}

    assert existing_names
    assert existing_urls
    assert not {row["name"].casefold() for row in _rows()} & existing_names
    assert not {_normalized_url(row["identity_url"]) for row in _rows()} & existing_urls


def test_deep_records_have_specific_primary_artifacts_and_candidate_channels() -> None:
    for row in _rows():
        if row["status"] != "deep_reviewed":
            continue
        artifact = row["artifact"]
        assert artifact["title"] and artifact["review"]
        assert artifact["type"] not in {"publication index", "paper listing", "official paper listing"}
        assert urlsplit(artifact["url"]).scheme == "https"
        assert len(row["more"]) >= 1
        assert set(row["channels"]) == {
            "research", "x", "papers", "github", "talks", "opportunities"
        }
        for url in row["channels"].values():
            assert url is None or url.startswith("https://")


def test_source_atlas_markdown_links_resolve_locally() -> None:
    for document in [*ATLAS.glob("*.md"), ROOT / "docs/research/README.md", ROOT / "README.md"]:
        text = document.read_text()
        for target in re.findall(r"\]\(([^)]+)\)", text):
            if target.startswith(("https://", "http://", "mailto:")):
                continue
            path, _, fragment = target.partition("#")
            linked = document.parent / path if path else document
            assert linked.exists(), f"{document}: {target}"
            if fragment and linked.suffix == ".md":
                headings = re.findall(r"^#{1,6}\s+(.+)$", linked.read_text(), re.MULTILINE)
                anchors = {
                    re.sub(r"[^\w\s-]", "", heading.casefold()).replace(" ", "-")
                    for heading in headings
                }
                assert fragment in anchors or f'id="{fragment}"' in linked.read_text(), (
                    f"{document}: {target}"
                )
