import json
import importlib.util
from hashlib import sha256
from pathlib import Path

import pytest

from getinfo.workbench import reading_stream as stream
from getinfo.workbench.ingest import Article
from getinfo.workbench import reading_chinese_sources as chinese
from test_reading_stream_demo import edition


def intake_module():
    path = Path(__file__).resolve().parents[1] / "scripts/append_chinese_stream_sources.py"
    spec = importlib.util.spec_from_file_location("append_chinese_stream_sources", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def html_fixture(key):
    if key == "deepseek-v32-zh":
        return '''<html><link rel="canonical" href="https://api-docs.deepseek.com/zh-cn/news/news251201/">
        <aside><a class="menu__link--active" href="/zh-cn/news/news251201/">DeepSeek-V3.2 正式版发布 2025/12/01</a></aside>
        <article><div class="theme-doc-markdown"><h1>DeepSeek V3.2 正式版：强化 Agent 能力，融入思考推理</h1>
        <p>这是测试正文，不是新闻原文。完整保留中文标点与段落。</p><h1>思考模式下的工具调用</h1>
        <p>最后一段用于验证没有摘要截断。</p><img src="/zh-cn/img/v3.2_thinking_with_tools.jpeg"><br>图片原始说明</div></article></html>'''.encode()
    return '''<html><div class="m-detail"><h1>轻量级易开发，8B参数释放大实力！科学多模态模型Intern-S1-mini开源</h1>
    <h4>来源：<a>上海人工智能实验室｜</a> 2025-08-21</h4><div class="m-txt">
    <p>这是测试正文，不是新闻原文。完整保留中文标点与段落。</p>
    <p><strong>轻量、高效、易用，共促科学模型繁荣</strong></p><p>最后一段用于验证没有摘要截断。</p>
    <img src="https://img.shlab.org.cn/pjlab/images/2025/08/638917185138410000.png"></div></div></html>'''.encode()


@pytest.mark.parametrize("key,date", [("deepseek-v32-zh", "2025-12-01"), ("shlab-intern-s1-mini-zh", "2025-08-21")])
def test_extraction_retains_full_chinese_text_images_and_publisher_date(key, date):
    intake = intake_module()
    article = intake.extract(key, html_fixture(key))
    assert article.published_at == date
    assert "完整保留中文标点与段落。" in article.body
    assert "最后一段用于验证没有摘要截断。" in article.body
    assert len(article.images) == 1
    assert article.images[0]["url"] in article.body
    assert article.author is None


@pytest.mark.parametrize("change", [lambda b: b.replace(b"2025/12/01", b"2026/12/05"),
                                    lambda b: b.replace(b"news251201/\"", b"wrong/\""),
                                    lambda b: b"<html><h1>Sign in</h1></html>"])
def test_extraction_rejects_wrong_date_identity_or_access_shell(change):
    with pytest.raises(ValueError):
        intake_module().extract("deepseek-v32-zh", change(html_fixture("deepseek-v32-zh")))


def test_catalog_accepts_bounded_chinese_addition_without_reordering_existing(edition, monkeypatch):
    root, store, editorial, rows = edition
    before, _, _ = stream.catalog(store, editorial)
    article = Article(
        "https://api-docs.deepseek.com/zh-cn/news/news251201/", "Chinese original",
        "Full original body", b"original", "text/html", published_at="2025-12-01")
    monkeypatch.setitem(chinese.SOURCES, "deepseek-v32-zh", dict(chinese.SOURCES["deepseek-v32-zh"],
        title=article.title, raw_hash=sha256(article.payload).hexdigest(), body_hash=sha256(article.body.encode()).hexdigest()))
    reader = store.reader(store.save_article(article)["id"])
    rows.append(dict(key="deepseek-v32-zh", eventId=reader["id"], documentId=reader["documentId"],
                     versionId=reader["versionId"], bodyHash=reader["bodyHash"], title=reader["title"],
                     url=article.url, publisher="DeepSeek", publishedAt=article.published_at,
                     author=None, kind="original", sections=stream.split_source_sections(article.body)))
    (root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    after, _, _ = stream.catalog(store, editorial)
    assert after[:-1] == before
    assert after[-1]["publishedAt"] == "2025-12-01"
    assert after[-1]["sections"][0]["body"] == "Full original body"


@pytest.fixture
def append_fixture(tmp_path, monkeypatch):
    intake = intake_module()
    home = tmp_path.resolve() / "public-review-home"
    monkeypatch.setenv("HOME", str(home))
    root = stream.workspace_path()
    store = intake.WorkbenchStore(root)
    rows = []
    for key in ("openai", "azure", "azure-latest", "mit", "paper"):
        article = Article("https://example.org/" + key, key, "Original " + key, key.encode(), "text/plain")
        r = store.reader(store.save_article(article)["id"])
        rows.append(dict(key=key, eventId=r["id"], documentId=r["documentId"], versionId=r["versionId"],
                         bodyHash=r["bodyHash"], title=key, url=article.url, publisher=key,
                         publishedAt=None, author=None, kind="original", sections=stream.split_source_sections(article.body)))
    (root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    view = stream.ReadingStream(store, [])
    view.action(stream.Action(type="note", itemId=rows[0]["eventId"], versionId=rows[0]["versionId"], value="Keep my draft"))
    bundle = tmp_path.resolve() / "bundle"
    (bundle / "media").mkdir(parents=True)
    # No downloaded publisher text in fixtures. Synthetic bytes exercise pinning and storage.
    for key, source in list(chinese.SOURCES.items()):
        raw = html_fixture(key)
        article = intake.extract(key, raw)
        image = b"synthetic-image-" + key.encode()
        digest = sha256(image).hexdigest()
        monkeypatch.setitem(chinese.SOURCES, key, dict(source, raw_hash=sha256(raw).hexdigest(),
            body_hash=sha256(article.body.encode()).hexdigest(),
            images=((article.images[0]["url"], "image/png", digest),)))
        (bundle / (key + ".html")).write_bytes(raw)
        (bundle / "media" / digest).write_bytes(image)
    return intake, home, root, store, bundle, rows, view.view()["state"]


def test_apply_preserves_old_rows_drafts_and_is_noop_on_repeat(append_fixture):
    intake, home, root, store, bundle, rows, state = append_fixture
    added = intake.apply(bundle, home, editorial=[])
    assert len(added) == 2
    manifest = root / "stream-sources.json"
    assert json.loads(manifest.read_bytes())["sources"][:5] == rows
    current = stream.ReadingStream(store, [])
    assert current.view()["state"] == state
    assert len(current.items) == 7
    for item in current.items[-2:]:
        assert item["focusedMedia"]["versionId"] == item["versionId"]
        assert "最后一段用于验证没有摘要截断。" in store.reader(item["id"])["body"]
        assert current.focused_assets[item["versionId"]]
    before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert intake.apply(bundle, home, editorial=[]) == []
    after = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert before == after


@pytest.mark.parametrize("part", ["body", "image"])
def test_invalid_bundle_has_no_destination_writes(append_fixture, part):
    intake, home, root, _, bundle, _, _ = append_fixture
    path = bundle / "deepseek-v32-zh.html" if part == "body" else next((bundle / "media").iterdir())
    path.write_bytes(path.read_bytes() + b"changed")
    before = {str(p): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="pinned version"):
        intake.apply(bundle, home, editorial=[])
    assert before == {str(p): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_apply_refuses_non_demo_home_and_symlink(append_fixture, tmp_path):
    intake, _, _, _, bundle, _, _ = append_fixture
    with pytest.raises(ValueError, match="isolated"):
        intake.apply(bundle, tmp_path / "daily")
    redirect = tmp_path / "redirect" / "public-review-home"
    redirect.parent.mkdir()
    redirect.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="isolated"):
        intake.apply(bundle, redirect)


def test_apply_refuses_conflicting_existing_source_version(append_fixture):
    intake, home, root, store, bundle, _, _ = append_fixture
    store.save_article(Article("https://api-docs.deepseek.com/zh-cn/news/news251201/",
                              "Other edition", "Different", b"different", "text/html"))
    before = (root / "stream-sources.json").read_bytes()
    with pytest.raises(ValueError, match="refusing to replace"):
        intake.apply(bundle, home, editorial=[])
    assert (root / "stream-sources.json").read_bytes() == before


def test_added_images_are_served_locally_without_network(append_fixture, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from getinfo.workbench.app import create_workbench_app
    intake, home, root, _, bundle, _, _ = append_fixture
    intake.apply(bundle, home, editorial=[])
    editorial = tmp_path / "editorial.json"
    editorial.write_text("[]")
    monkeypatch.setattr(stream, "EDITORIAL", editorial)
    with TestClient(create_workbench_app(root, reading_stream_demo=True, start_worker=False),
                    base_url="http://127.0.0.1:5253") as client:
        view = client.get(stream.PREFIX).json()
        for item in view["items"][-2:]:
            block = next(iter(item["focusedMedia"]["sections"].values()))[0]
            digest = block["images"][0]["assetId"]
            response = client.get(stream.PREFIX + "/asset/" + item["versionId"], params={"media": digest})
            assert response.status_code == 200
            assert response.content == (bundle / "media" / digest).read_bytes()
        assert client.get(stream.PREFIX + "/asset/stale", params={"media": digest}).status_code == 403


def test_available_live_capture_is_complete_and_version_pinned():
    bundle = Path(__file__).resolve().parents[1] / "artifacts/runs/2026-12-05/chinese-stream-intake/capture"
    if not bundle.is_dir():
        pytest.skip("Local capture is intentionally not committed")
    articles = intake_module().verify(bundle)
    assert [(len(a.body), len(a.images), a.published_at) for a in articles.values()] == [
        (3237, 5, "2025-12-01"), (2143, 1, "2025-08-21")]
