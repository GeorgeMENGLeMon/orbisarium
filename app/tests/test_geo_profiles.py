import json

import pytest

from getinfo.collector_v2.geo import SCHEMA
from getinfo.collector_v2.profiles import import_profiles, profile, search
from getinfo.collector_v2.store import CollectorV2Store


def test_directory_is_local_atomic_versioned_and_bidirectional(tmp_path):
    store = CollectorV2Store(tmp_path / "overlay")
    with store.connection() as c:
        c.executescript(SCHEMA)
    url = "https://example.org/"
    path = tmp_path / "profiles.json"
    a = {
        "id": "a",
        "category": "研究人员",
        "title": "Example",
        "context": "lab",
        "summary": "paper",
        "sources": [["source", url]],
        "state": "candidate",
        "priority": 1,
    }
    b = {**a, "id": "b", "title": "Systems Lab", "category": "实验室"}
    data = {"schema": 1, "profiles": [a, b], "links": [["a", "b", "mention", url]]}
    path.write_text(json.dumps(data))
    for _ in range(2):
        assert import_profiles(store, path) == 2
    assert search(store, q="systems")["total"] == 1
    assert profile(store, "a")["neighbors"][0]["id"] == "b"
    assert profile(store, "b")["neighbors"][0]["id"] == "a"
    b["summary"] = "new"
    path.write_text(json.dumps(data))
    import_profiles(store, path)
    data["links"][0][1] = "unknown"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        import_profiles(store, path)
    assert profile(store, "b")["summary"] == "new"
    with store.connection() as c:
        assert c.execute("SELECT count(*) FROM geo_profile_versions").fetchone()[0] == 3
        assert c.execute("SELECT count(*) FROM documents").fetchone()[0] == 0
