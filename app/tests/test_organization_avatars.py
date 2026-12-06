from hashlib import sha256
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from getinfo.workbench import reading_chinese_sources as chinese
from getinfo.workbench import reading_stream as stream
from scripts.prepare_organization_avatars import prepare
from test_chinese_stream_intake import append_fixture


@pytest.fixture
def icons(tmp_path, monkeypatch):
    bundle = tmp_path / chinese.BUNDLE_DIR
    bundle.mkdir()
    data = b"synthetic icon for hash validation"
    for key, org in list(chinese.ORGANIZATIONS.items()):
        raw = f'<link rel="shortcut icon" href="{org["logoUrl"]}">'.encode()
        monkeypatch.setitem(chinese.SOURCES, key, dict(chinese.SOURCES[key], raw_hash=sha256(raw).hexdigest()))
        monkeypatch.setitem(chinese.ORGANIZATIONS, key, dict(org, sha256=sha256(data).hexdigest()))
        (bundle / (key + ".html")).write_bytes(raw)
    def fetch(url, **kwargs):
        kwargs["redirect_policy"](url)
        assert kwargs["max_bytes"] == 262144
        org = next(o for o in chinese.ORGANIZATIONS.values() if o["logoUrl"] == url)
        return SimpleNamespace(url=url, content_type=org["mime"], payload=data)
    return bundle, data, fetch


def test_capture_is_additive_idempotent_and_offline_by_default(icons):
    bundle, data, fetch = icons
    originals = {p: p.read_bytes() for p in bundle.iterdir()}
    assert all(r["status"] == "missing" for r in prepare(bundle))
    assert all(r["status"] == "verified" for r in prepare(bundle, True, fetch))
    assert all(p.read_bytes() == b for p, b in originals.items())
    before = {p: p.read_bytes() for p in bundle.rglob("*") if p.is_file()}
    prepare(bundle, True, lambda *a, **kw: pytest.fail("Unexpected network"))
    assert before == {p: p.read_bytes() for p in bundle.rglob("*") if p.is_file()}


@pytest.mark.parametrize("part", ["image", "receipt", "symlink"])
def test_tampered_or_linked_logo_is_rejected(icons, part):
    bundle, _, fetch = icons
    prepare(bundle, True, fetch)
    key = next(iter(chinese.ORGANIZATIONS))
    slot = bundle / "organization-logos" / chinese.ORGANIZATIONS[key]["id"]
    if part == "symlink":
        (slot / "image").rename(slot / "original")
        (slot / "image").symlink_to(slot / "original")
    else:
        (slot / ("image" if part == "image" else "receipt.json")).write_bytes(b"changed")
    with pytest.raises(ValueError):
        chinese.organization_logo(bundle, key)


def test_wrong_response_has_no_logo_writes(icons):
    bundle, _, _ = icons
    with pytest.raises(ValueError, match="hash changed"):
        prepare(bundle, True, lambda url, **kw: SimpleNamespace(url=url, content_type="text/html", payload=b"bad"))
    assert not (bundle / "organization-logos").exists()


def test_graph_identity_no_follow_claim_and_safe_offline_serving(append_fixture, monkeypatch, tmp_path):
    intake, home, root, store, bundle, rows, state = append_fixture
    intake.apply(bundle, home, editorial=[])
    items, graph, _ = stream.catalog(store, [])
    for item in items[-2:]:
        node = next(n for n in graph["nodes"] if n["id"] == item["sourceOrganizationId"])
        assert node["kind"] == "publisher" and node["entityType"] == "organization"
        assert node["avatarUrl"] is None
        assert not any("follow" in k.lower() for k in node)
        assert [e["kind"] for e in graph["edges"] if e["source"] == node["id"]] == ["published"]
    data = b"synthetic pinned icon"
    for key, org in list(chinese.ORGANIZATIONS.items()):
        monkeypatch.setitem(chinese.ORGANIZATIONS, key, dict(org, sha256=sha256(data).hexdigest()))
        slot = root / chinese.BUNDLE_DIR / "organization-logos" / org["id"]
        slot.mkdir(parents=True)
        (slot / "image").write_bytes(data)
        (slot / "receipt.json").write_text(json.dumps(chinese.logo_receipt(key)))
    editorial = tmp_path / "empty-editorial.json"
    editorial.write_text("[]")
    monkeypatch.setattr(stream, "EDITORIAL", editorial)
    app = FastAPI()
    current = stream.install_routes(app, store)
    assert current.view()["state"] == state
    with TestClient(app) as client:
        for item in current.items[-2:]:
            node = next(n for n in current.graph["nodes"] if n["id"] == item["sourceOrganizationId"])
            assert item["avatarUrl"] == node["avatarUrl"]
            response = client.get(node["avatarUrl"])
            assert response.content == data
            assert response.headers["x-content-type-options"] == "nosniff"
            assert "sandbox" in response.headers["content-security-policy"]
        assert client.get(stream.PREFIX + "/logos/unknown").status_code == 404
