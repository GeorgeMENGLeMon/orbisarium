import os
import sys
from unittest.mock import Mock

import pytest

from scripts import prepare_forecast_demo as demo


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    root.mkdir()
    monkeypatch.setattr(demo, "ROOT", root)
    monkeypatch.setattr(sys, "argv", ["prepare_forecast_demo.py"])
    umask = os.umask(0o077)
    try:
        yield root
    finally:
        os.umask(umask)


def test_missing_demo_verify_does_not_fetch_or_create_data(isolated, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prepare_forecast_demo.py", "--verify"])
    monkeypatch.setattr(demo, "download", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="No prepared demo"):
        demo.main()
    assert not list(isolated.iterdir())


@pytest.mark.parametrize("link", ["hard", "symbolic"])
def test_reject_link_before_opening_store(isolated, monkeypatch, link):
    target = isolated.parent / "untouched"
    target.write_bytes(b"not a demo")
    data = isolated / "data"
    data.mkdir()
    db = data / "runtime.sqlite"
    if link == "hard":
        db.hardlink_to(target)
    else:
        db.symlink_to(target)
    monkeypatch.setattr(demo, "WorkbenchStore", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="linked or special"):
        demo.main()
    assert target.read_bytes() == b"not a demo"


def test_unverified_capture_is_not_published(isolated, monkeypatch):
    incoming = isolated / "incoming"
    incoming.mkdir()
    (incoming / "agent.html").write_bytes(b"<p>Summary only</p>")
    monkeypatch.setattr(sys, "argv", ["prepare_forecast_demo.py", "--from-captures"])
    with pytest.raises(ValueError, match="Incorrect original capture"):
        demo.main()
    assert list(isolated.iterdir()) == [incoming]
