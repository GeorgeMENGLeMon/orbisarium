from pathlib import Path
import sys

import pytest
import uvicorn

from scripts import serve_reading_stream as launcher
from scripts.serve_reading_stream import approved_project_key
from getinfo.workbench.reading_stream import workspace_path


def test_only_named_private_file_is_used(tmp_path, monkeypatch):
    path = tmp_path / ".env.local"
    dummy = "sk-proj-" + "fixture"
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-value-must-not-be-used")
    with pytest.raises(FileNotFoundError):
        approved_project_key(path)
    path.write_text("export OPENAI_API_KEY=" + dummy + "\n")
    path.chmod(0o600)
    assert approved_project_key(path) == dummy
    path.chmod(0o644)
    with pytest.raises(ValueError, match="private"):
        approved_project_key(path)


def test_refuses_redirected_or_ambiguous_key(tmp_path):
    path = tmp_path / "source"
    path.write_text("OPENAI_API_KEY=sk-proj-fixture\n" * 2)
    path.chmod(0o600)
    with pytest.raises(ValueError, match="one Platform"):
        approved_project_key(path)
    link = tmp_path / ".env.local"
    link.symlink_to(path)
    with pytest.raises(OSError):
        approved_project_key(link)


@pytest.mark.parametrize("args", [
    ["--port", "5255"],
    ["--public-copy"],
    ["--public-copy", "--port", "5254"],
    ["--public-copy", "--port", "5255", "--openai-agent"],
    ["--public-copy", "--port", "5255", "--ollama-agent"],
    ["--public-copy", "--port", "5255", "--publisher-layout"],
])
def test_replay_refuses_live_ports_and_optional_live_features(tmp_path, monkeypatch, capsys, args):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["serve_reading_stream.py", "--build", "--rss-replay", *args])
    with pytest.raises(SystemExit) as exc:
        launcher.main()
    assert exc.value.code == 2
    incompatible = {"--openai-agent", "--publisher-layout", "--ollama-agent"}.intersection(args)
    message = "--rss-replay cannot use" if incompatible else "--rss-replay requires"
    assert message in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_replay_refuses_linked_home_before_any_build(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    builds = tmp_path / "Library/Application Support/Orbisarium/DemoBuilds"
    live_home = builds / "reading-stream-v1-5254/public-review-home"
    live_home.mkdir(parents=True)
    replay = builds / "reading-stream-rss-replay-5255"
    replay.mkdir()
    (replay / "rss-replay-home").symlink_to(live_home, target_is_directory=True)
    monkeypatch.setattr(sys, "argv", [
        "serve_reading_stream.py", "--build", "--public-copy", "--rss-replay", "--port", "5255",
    ])
    with pytest.raises(SystemExit) as exc:
        launcher.main()
    assert exc.value.code == 2
    assert "linked replay" in capsys.readouterr().err
    assert not list(live_home.iterdir())
    assert not (replay / "webui").exists()


def test_replay_offline_bootstrap_does_not_copy_live_database(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    monkeypatch.syspath_prepend(str(launcher.ROOT / "scripts"))
    from prepare_stream_demo import INDEXES, URLS

    source = workspace_path()
    (source / "originals").mkdir(parents=True)
    (source / "data").mkdir()
    (source / "data/runtime.sqlite").write_bytes(b"source database must not be copied")
    names = {*INDEXES, *(key + ".html" for key in URLS)}
    for name in names:
        (source / "originals" / name).write_text(name)

    build_dir = tmp_path / "Library/Application Support/Orbisarium/DemoBuilds/reading-stream-rss-replay-5255"
    assets = build_dir / "webui"
    assets.mkdir(parents=True)
    (assets / "reading-stream.html").touch()
    home = build_dir / "rss-replay-home"
    prepared = []
    served = []

    def prepare(command, *, check):
        assert check and command == [sys.executable, str(launcher.ROOT / "scripts/prepare_stream_demo.py"), "--offline"]
        assert Path.home() == home
        dest = workspace_path()
        assert {p.name for p in (dest / "originals").iterdir()} == names
        assert not (dest / "data").exists()
        prepared.append(dest)

    def build_app(path, *, api_key, rss_replay, reading_ollama, openai_proxy_port):
        assert path == assets and api_key is None and rss_replay is True and not reading_ollama and openai_proxy_port is None
        assert Path.home() == home and workspace_path() == prepared[0]
        return "replay-app"

    monkeypatch.setattr(launcher.subprocess, "run", prepare)
    monkeypatch.setattr(launcher, "build_app", build_app)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: served.append((app, kwargs)))
    monkeypatch.setattr(sys, "argv", [
        "serve_reading_stream.py", "--public-copy", "--rss-replay", "--port", "5255",
    ])
    launcher.main()
    assert served == [("replay-app", {"host": "127.0.0.1", "port": 5255, "access_log": False})]
    assert (source / "data/runtime.sqlite").read_bytes() == b"source database must not be copied"
