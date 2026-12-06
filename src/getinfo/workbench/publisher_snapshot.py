"""Location and browser boundary of a version-bound, script-free publisher page."""
from hashlib import sha256
from pathlib import Path


def snapshot_file(root: Path, version_id: str) -> Path:
    return root / "publisher-layouts" / (sha256(version_id.encode()).hexdigest() + ".html")


SNAPSHOT_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'self'; "
                "sandbox allow-popups allow-popups-to-escape-sandbox")
