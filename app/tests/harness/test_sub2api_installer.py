from __future__ import annotations

from pathlib import Path


def test_sub2api_installer_preserves_host_services_and_secret_boundaries() -> None:
    script = Path("scripts/install_sub2api_host.sh").read_text(encoding="utf-8")

    assert "SERVER_HOST=127.0.0.1" in script
    assert "sha256sum" in script
    assert "systemctl disable --now redis-server.service" not in script
    assert 'psql -v ON_ERROR_STOP=1 -c' not in script
    assert "SUB2API_POSTGRES_UNIT" in script
