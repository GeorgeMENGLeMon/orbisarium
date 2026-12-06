"""Capture two pinned official icons into an existing isolated Chinese capture bundle.

No database, source manifest, reading state or service changes. Existing slots are
verified, never replaced. Without --capture this command only verifies local slots.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from getinfo.workbench import reading_chinese_sources as sources
from getinfo.workbench.focused_png_cache import direct
from getinfo.workbench.network import fetch


def prepare(bundle, capture=False, fetcher=fetch):
    bundle = direct(bundle)
    if bundle.name != sources.BUNDLE_DIR or not bundle.is_dir():
        raise ValueError("Use the existing isolated Chinese capture bundle")
    repo = Path(__file__).resolve().parents[1]
    if bundle.is_relative_to(repo):
        raise ValueError("Downloaded bytes must stay outside Git")
    # Verify both declarations before writing either slot.
    for key, org in sources.ORGANIZATIONS.items():
        raw = sources.checked_bytes(bundle / (key + ".html"), sources.SOURCES[key]["raw_hash"])
        page = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
        declared = [urljoin(sources.CHINESE_URLS[key], link["href"])
                    for link in page.select("link[rel~=icon][href]")]
        if org["logoUrl"] not in declared:
            raise ValueError("Icon not declared by the pinned official original")
        sources.organization_logo(bundle, key)
    result = []
    for key, org in sources.ORGANIZATIONS.items():
        existing = sources.organization_logo(bundle, key)
        if existing is None and capture:
            url = org["logoUrl"]
            def exact(target):
                if target != url:
                    raise ValueError("Official icon redirect refused")
            response = fetcher(url, max_bytes=262144, deadline_seconds=20,
                               redirect_policy=exact, trusted_proxy_hosts=frozenset({urlsplit(url).hostname}))
            if (response.url != url or response.content_type.split(";")[0] != org["mime"]
                    or sources.sha256(response.payload).hexdigest() != org["sha256"]):
                raise ValueError("Official icon URL, MIME or hash changed")
            parent = direct(bundle / "organization-logos")
            parent.mkdir(mode=0o700, exist_ok=True)
            with TemporaryDirectory(dir=parent) as tmp:
                stage = Path(tmp) / "slot"
                stage.mkdir()
                (stage / "image").write_bytes(response.payload)
                (stage / "receipt.json").write_text(json.dumps(sources.logo_receipt(key), indent=2) + "\n")
                stage.rename(parent / org["id"])
            existing = sources.organization_logo(bundle, key)
        result.append(dict(status="verified" if existing else "missing", **sources.logo_receipt(key)))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(prepare(args.bundle, args.capture), indent=2))
