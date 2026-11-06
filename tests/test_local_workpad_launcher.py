import importlib.util
from pathlib import Path
import pytest


def launcher():
    path = Path(__file__).resolve().parents[1] / 'scripts/local_workpad.py'
    spec = importlib.util.spec_from_file_location('local_workpad_launcher', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_launcher_does_not_create_or_seed_a_missing_workspace(tmp_path):
    module = launcher()
    root = tmp_path / 'missing'
    with pytest.raises(SystemExit) as error:
        module.main(['--root', str(root), '--no-browser'])
    assert error.value.code == 2
    assert not root.exists()


def test_reusing_a_matching_manual_workpad_does_not_launch_another_server(tmp_path, monkeypatch, capsys):
    from getinfo.workbench.store import WorkbenchStore
    module = launcher()
    root = tmp_path / 'state'
    WorkbenchStore(root)
    assets = tmp_path / 'ui'
    assets.mkdir()
    (assets / 'index.html').write_text('Local UI')
    monkeypatch.setattr(module, 'matching_workpad', lambda port, requested: port == 5186 and requested == root.resolve())
    assert module.main(['--root', str(root), '--assets', str(assets), '--no-browser']) == 0
    assert 'same local workspace already running' in capsys.readouterr().out


def test_default_build_still_requires_explicit_static_assets(tmp_path):
    from getinfo.core import build_app
    with pytest.raises(ValueError, match='Built frontend'):
        build_app(tmp_path / 'state', tmp_path / 'missing-ui', local_workpad=True)
