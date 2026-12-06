from pathlib import Path
import socket

from fastapi.testclient import TestClient
import pytest


def test_preview_contains_synthetic_researcher_materials_without_network(tmp_path, monkeypatch):
    from course_preview import create_course_app

    def forbidden_network(*args, **kwargs):
        raise AssertionError("Course preview attempted an external connection")

    monkeypatch.setattr(socket, "create_connection", forbidden_network)
    app = create_course_app(tmp_path / "course")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        status = client.get("/api/course/status").json()
        assert status["dataMode"] == "synthetic"
        assert status["liveAcquisition"] is False
        assert status["nativeExecution"] is False
        assert status["automaticScheduling"] is False
        assert client.get("/favicon.ico").status_code == 204
        timeline = client.get("/api/v1/workbench/timeline").json()
        assert timeline["total"] == 3
        reader = client.get("/api/v1/workbench/events/" + timeline["items"][0]["id"]).json()
        assert "合成示例" in reader["body"]
        profile = client.get("/api/v1/workbench/targets/course_researcher_lin").json()
        assert profile["identity"]["name"] == "Lin · 合成示例"
        assert profile["activity"]
        assert client.get("/api/v1/research/synthetic/search?query=ReAct").status_code == 200
        assert client.get("/api/v1/research/grounded/search?query=ReAct").status_code == 503


def test_saved_state_and_annotation_survive_restart_without_duplicate_seeds(tmp_path):
    from course_preview import create_course_app

    root = tmp_path / "course"
    app = create_course_app(root)
    store = app.state.workbench
    event_id = store.timeline()["items"][0]["id"]
    item = store.reader(event_id)
    from getinfo.workbench.store import annotation_blocks
    blocks = annotation_blocks(item["body"])
    block_id, text = next((key, value) for key, value in blocks.items() if len(value) >= 4)
    note = store.create_annotation(event_id, {
        "versionId": item["versionId"], "bodyHash": item["bodyHash"],
        "blockId": block_id, "startOffset": 0, "endOffset": 4,
        "quoteText": text[:4], "note": "Check the original conditions",
    })
    store.set_state(event_id, {"saved": True})
    reopened = create_course_app(root).state.workbench
    assert reopened.timeline()["total"] == 3
    assert reopened.reader(event_id)["state"]["saved"] is True
    assert reopened.annotations(event_id)["active"][0]["id"] == note["id"]


@pytest.mark.parametrize("path", ["/imports", "/refresh", "/jobs/example/retry", "/investigations"])
def test_preview_does_not_enqueue_acquisition_or_native_execution(tmp_path, path):
    from course_preview import create_course_app

    app = create_course_app(tmp_path / "course")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = client.get("/api/v1/workbench/session").json()["token"]
        response = client.post("/api/v1/workbench" + path,
            headers={"origin": "http://127.0.0.1", "x-workbench-token": token},
            json={"url": "https://example.org/article"})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "course_capability_disabled"
        assert client.get("/api/v1/workbench/jobs").json()["items"] == []
    assert app.state.runner.thread is None
    assert app.state.runner.investigator is None


def test_existing_noncourse_directory_is_rejected_without_touching_it(tmp_path):
    from course_preview import create_course_app

    root = tmp_path / "existing"
    root.mkdir()
    sentinel = root / "personal.txt"
    sentinel.write_text("existing personal content")
    with pytest.raises(ValueError, match="course"):
        create_course_app(root)
    assert sentinel.read_text() == "existing personal content"
    assert list(root.iterdir()) == [sentinel]


def test_missing_frontend_build_does_not_create_state(tmp_path):
    from course_preview import create_course_app

    root = tmp_path / "course"
    with pytest.raises(ValueError, match="build"):
        create_course_app(root, assets=tmp_path / "missing")
    assert not root.exists()


def test_private_runtime_descendant_is_rejected_before_any_write(tmp_path, monkeypatch):
    from course_preview import create_course_app

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    protected = tmp_path / "home/.local/share/getinformation/workbench"
    candidate = protected / "new-course-folder"
    with pytest.raises(ValueError, match="private"):
        create_course_app(candidate)
    assert not protected.exists()


def test_absent_course_fixture_fails_before_creating_state(tmp_path, monkeypatch):
    import course_preview

    monkeypatch.setattr(course_preview, "PACKET", tmp_path / "absent.json")
    root = tmp_path / "course"
    with pytest.raises(ValueError, match="editable"):
        course_preview.create_course_app(root)
    assert not root.exists()


def test_course_and_original_app_sessions_do_not_invalidate_each_other(tmp_path):
    from course_preview import create_course_app
    from getinfo.workbench.app import create_workbench_app
    from getinfo.workbench.ingest import Article

    original = create_workbench_app(tmp_path / "original", start_worker=False)
    event_id = original.state.workbench.save_article(Article(
        "https://example.invalid/original", "Original app fixture", "Original fixture body.",
        b"Original fixture body.", "text/plain"))["id"]
    course = create_course_app(tmp_path / "course")
    with TestClient(original, base_url="http://127.0.0.1:8173") as first, TestClient(course, base_url="http://127.0.0.1:5193") as second:
        first_token = first.get("/api/v1/workbench/session").json()["token"]
        second.cookies.update(first.cookies)
        second_token = second.get("/api/v1/workbench/session").json()["token"]
        first.cookies.update(second.cookies)
        result = first.patch("/api/v1/workbench/events/" + event_id + "/state",
            headers={"origin": "http://127.0.0.1:8173", "x-workbench-token": first_token},
            json={"saved": True})
        assert result.status_code == 200
        first.get("/api/v1/workbench/session")
        second.cookies.update(first.cookies)
        course_id = second.get("/api/v1/workbench/timeline").json()["items"][0]["id"]
        result = second.patch("/api/v1/workbench/events/" + course_id + "/state",
            headers={"origin": "http://127.0.0.1:5193", "x-workbench-token": second_token},
            json={"saved": True})
        assert result.status_code == 200
