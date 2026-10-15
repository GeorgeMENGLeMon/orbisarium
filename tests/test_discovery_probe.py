import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace


def test_failed_probe_does_not_export_sdk_stderr_or_credentials(tmp_path, monkeypatch):
    client_module = ModuleType("openai_codex.client")
    secret = "private-session-token-marker"

    class FailedClient:
        def __init__(self, *_args, **_kwargs):
            self._stderr_lines = ["Authorization: Bearer " + secret]
        def start(self):
            raise RuntimeError(secret)
        def close(self):
            pass

    client_module.CodexClient = FailedClient
    client_module.CodexConfig = lambda **kwargs: kwargs
    client_module._resolve_codex_bin = lambda *_args: Path("/trusted/bundled/codex")
    monkeypatch.setitem(sys.modules, "openai_codex", SimpleNamespace(__version__="test"))
    monkeypatch.setitem(sys.modules, "openai_codex.client", client_module)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    script = Path(__file__).resolve().parents[1] / "scripts/probe_codex_discovery.py"
    spec = importlib.util.spec_from_file_location("discovery_probe_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    receipt = module.probe(tmp_path / "probe")
    assert receipt["modelRequests"] == 0
    assert receipt["errorType"] == "RuntimeError"
    assert secret not in json.dumps(receipt)
