import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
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
    monkeypatch.setattr(module, 'matching_ui', lambda url, directory: directory == assets)
    assert module.main(['--root', str(root), '--assets', str(assets), '--no-browser']) == 0
    assert 'same local workspace already running' in capsys.readouterr().out


def test_default_build_still_requires_explicit_static_assets(tmp_path):
    from getinfo.core import build_app
    with pytest.raises(ValueError, match='Built frontend'):
        build_app(tmp_path / 'state', tmp_path / 'missing-ui', local_workpad=True)


@pytest.mark.parametrize(('command', 'args', 'script', 'forwarded'), [
    ('orbi-proto', [], 'local_workpad.py', []),
    ('orbi-proto', ['--root', '/local data', '--no-browser'], 'local_workpad.py', ['--root', '/local data', '--no-browser']),
    ('orbi-proto', ['--demo', '--no-browser'], 'preview_prototype.py', ['--no-browser']),
    ('orbi-proto', ['--no-browser', '--original'], 'preview_prototype.py', ['--no-browser', '--original']),
    ('orbi-proto', ['--directory', '/built demo', '--no-browser'], 'preview_prototype.py', ['--directory', '/built demo', '--no-browser']),
    ('orbi-workpad', ['--no-browser'], 'local_workpad.py', ['--no-browser']),
])
def test_shell_entry_keeps_real_local_and_explicit_demo_modes_separate(tmp_path, command, args, script, forwarded):
    if not shutil.which('zsh'):
        pytest.skip('zsh shell shortcut is platform-specific')
    repo = tmp_path / 'checkout with spaces'
    (repo / 'scripts').mkdir(parents=True)
    for name in ('local_workpad.py', 'preview_prototype.py'):
        (repo / 'scripts' / name).write_text('')
    interpreter = tmp_path / 'print-arguments'
    interpreter.write_text('#!/bin/sh\nprintf \'%s\\n\' "$@"\n')
    interpreter.chmod(0o700)
    shortcut = Path(__file__).resolve().parents[1] / 'scripts/orbisarium.zsh'
    result = subprocess.run(
        ['zsh', '-f', '-c', 'source "$1"; shift; "$@"', 'shortcut-test', str(shortcut), command, *args],
        env={**os.environ, 'ORBISARIUM_REPO': str(repo), 'ORBISARIUM_PYTHON': str(interpreter)},
        text=True, capture_output=True, timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [str(repo / 'scripts' / script), *forwarded]
