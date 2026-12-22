import sqlite3

import pytest
from fastapi import HTTPException

from getinfo.collector_v2.geo import SCHEMA, import_radar, save
from getinfo.collector_v2.geo_routes import Draft, Review, board, propose, review
from getinfo.collector_v2.geo_sources import parse
from getinfo.collector_v2.store import CollectorV2Store


@pytest.fixture
def store(tmp_path):
    s = CollectorV2Store(tmp_path / "overlay")
    with s.connection() as c:
        c.executescript(SCHEMA)
    return s


def test_radar_local_projection(tmp_path, store):
    root = tmp_path / "radar"
    (root / "data").mkdir(parents=True)
    file = root / "data/radar.sqlite"
    with sqlite3.connect(file) as c:
        c.executescript("""
        CREATE TABLE organizations(id,name,country,website);
        INSERT INTO organizations VALUES(1,'Test','US','https://example.org');
        CREATE TABLE rankings(org_id,scheme,edition,rank,rank_label,observed_at);
        INSERT INTO rankings VALUES(1,'qs_cs','2026',200,'=200','2026-01-01');
        CREATE TABLE ranking_imports(edition,scheme,complete);
        INSERT INTO ranking_imports VALUES('2026','qs_cs',1);
        CREATE TABLE records(org_id,name,kind,cycle,status,evidence,url,updated_at);
        CREATE TABLE user_state(note);
        INSERT INTO user_state VALUES('local secret');
        """)
    original = file.read_bytes()
    for _ in range(2):
        assert import_radar(store, root) == 1
    assert file.read_bytes() == original
    assert board(store, "高校")["total"] == 1
    assert "local secret" not in str(board(store))


def test_snapshots_and_review(store):
    source = ("岗位", "Example", "ashby", "https://example.org")
    rows = {str(i): (f"https://example.org/{i}", f"test{i}", f"JD {i}", "") for i in range(5)}
    save(store, source, rows)
    b = board(store)
    assert b["scans"][0]["added"] is None
    version = b["items"][0]["version"]
    del rows["4"]
    save(store, source, rows)
    assert board(store)["scans"][0]["missing"] == 0
    save(store, source, rows)
    assert board(store)["scans"][0]["missing"] == 1
    with pytest.raises(ValueError):
        save(store, source, dict(list(rows.items())[:1]))
    assert board(store)["total"] == 4
    for n in range(2):
        result = propose(store, Draft(question="实验怎么做", versions=[version]))
        assert not result["payload"]["modelUsed"]
        with pytest.raises(HTTPException):
            review(store, result["id"], Review(claim="test", humanReviewed=False))
        review(store, result["id"], Review(claim=f"test {n}", humanReviewed=True))
        with pytest.raises(HTTPException):
            review(store, result["id"], Review(claim="again", humanReviewed=True))
    with store.connection() as c:
        assert c.execute("select count(supersedes_judgment_id) from judgments").fetchone()[0] == 1


def test_private_and_unknown_never_sent(store):
    fake = store.upsert_document_version(
        url="https://example.org", title="secret", body="secret", source_kind="clip"
    )
    with pytest.raises(HTTPException) as err:
        propose(
            store,
            Draft(question="question", versions=[fake["versionId"]], useModel=True),
            lambda **kw: pytest.fail("should not invoke model"),
        )
    assert err.value.status_code == 403


def test_model_evidence_contract(store):
    save(
        store,
        ("研究", "Lab", "feed", "https://example.org"),
        {"x": ("https://example.org", "title", "body", "")},
    )
    version = board(store)["items"][0]["version"]

    def fake(**params):
        assert version in params["prompt"]
        return {k: "test" for k in params["required_keys"]}, {}, {"model": "fixture"}

    result = propose(store, Draft(question="questions", versions=[version], useModel=True), fake)
    assert result["payload"]["model"] == "fixture"
    assert result["reviewStatus"] == "pending_review"


def test_bad_board_and_id_dedup():
    source = ("岗位", "Example", "ashby", "https://example.org")
    with pytest.raises(ValueError):
        parse(source, b'{"jobs":[]}')
    row = b'{"title":"a","location":"b","descriptionPlain":"c","id":"1","jobUrl":"https://example.org"}'
    assert len(parse(source, b'{"jobs":[' + row + b"," + row + b"]}")) == 1


def test_paper_crossposts_share_one_result(store):
    for channel in ("AI", "DC"):
        save(
            store,
            ("论文", channel, "feed", "https://example.org"),
            {"p": ("https://arxiv.org/abs/2612.12345", "example", channel, "2026-12-01")},
        )
    b = board(store)
    assert b["counts"]["论文"] == b["total"] == 1
    assert set(b["items"][0]["publisher"].split(",")) == {"AI", "DC"}


def test_sec_preserves_quarter_and_ytd():
    import json

    data = {
        "entityName": "Demo",
        "cik": 123,
        "facts": {
            "us-gaap": {
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "filed": "2025-10-01",
                                "form": "10-Q",
                                "end": "2025-09-30",
                                "start": start,
                                "val": value,
                                "accn": "123",
                            }
                            for start, value in (("2025-07-01", 15), ("2025-01-01", 30))
                        ]
                    }
                }
            }
        },
    }
    result = parse(("财报", "Demo", "sec", "https://example.org"), json.dumps(data).encode())
    assert "2025-07-01" in result["123"][2] and "2025-01-01" in result["123"][2]
