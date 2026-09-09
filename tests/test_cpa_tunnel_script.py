from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "ensure_cpa_tunnel.sh"


def test_cpa_tunnel_script_is_safe_and_self_healing() -> None:
    text = SCRIPT.read_text(encoding="utf-8")

    assert "ExitOnForwardFailure=yes" in text
    assert "ServerAliveInterval=30" in text
    assert "ServerAliveCountMax=3" in text
    assert "GETINFO_CPA_SSH_ALIAS" in text
    assert "GETINFO_CPA_LOCAL_PORT" in text
    assert "CPA_API_KEY" not in text
    assert "GETINFO_CPA_API_KEY" not in text
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)
