"""Offline reader for the ten PNG slots in the reviewed public editions. No transport."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import struct

from .reading_public_sources import URLS


@dataclass(frozen=True)
class Edition:
    key: str
    version: str
    original_hash: str
    urls: tuple[str, ...]


EDITIONS = (
    Edition("mit", "source_document_version_bbb63a6a3b0ec5511779ec7d0b03af17",
            "add2795340f67b37fced0fc1243cc9a201bb97b94227464e3355cdd34101e245",
            ("https://news.mit.edu/sites/default/files/styles/news_article__image_gallery/public/images/"
             "202611/Workspace_Models_-_MIT_News3.png?itok=ufBp2wqO",)),
    Edition("paper", "source_document_version_28d76254f53b1a644e1056d0297cbe94",
            "b7141b136730ccdf40390020fdd1f7b47aeef955e9e5e03508db9f53ba9dde3d",
            tuple(URLS["paper"] + "/" + path for path in (
                "wsm_teaser_2_cropped.png", "figs/synthetic.png", "newsysfig_crop_drawio_cropped_compressed.png",
                "vlm_prompt_fig_new.png", "figs/filmstrips.png", "figs/traj_5.png", "figs/vlm_firing.png",
                "figs/wksp_pca.png", "figs/half_task.png"))),
)
# PublicSession's existing per-resource byte limit. Also bound expanded pixel memory.
MAX_BYTES = 12_000_000
MAX_PIXELS = 24_000_000


def sha(data):
    return sha256(data).hexdigest()


def direct(path):
    if path.absolute() != path.resolve():
        raise ValueError("Redirected focused PNG cache path")
    return path


def slot(root, edition, url):
    if url not in edition.urls:
        raise ValueError("Not an approved PNG on this version")
    return direct(Path(root) / "focused-pngs" / edition.version / sha(url.encode()))


def read_bounded(path, limit):
    with os.fdopen(os.open(direct(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not 0 < st.st_size <= limit:
            raise ValueError("Not a bounded unlinked capture file")
        data = f.read(limit + 1)
        if len(data) != st.st_size:
            raise ValueError("Capture file changed during read")
        return data


def png_size(data):
    if (len(data) < 45 or len(data) > MAX_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
            or not data.endswith(b"\0\0\0\0IEND\xaeB`\x82")):
        raise ValueError("Not a complete bounded PNG")
    width, height = struct.unpack(">II", data[16:24])
    if not width or not height or width * height > MAX_PIXELS:
        raise ValueError("PNG dimensions outside the capture budget")
    return width, height


def receipt(edition, url, data):
    width, height = png_size(data)
    return dict(schema=1, articleUrl=URLS[edition.key], versionId=edition.version, originalSha256=edition.original_hash,
                url=url, mime="image/png", sha256=sha(data), bytes=len(data), width=width, height=height)


def read_slot(root, edition, url):
    path = slot(root, edition, url)
    if not path.exists():
        return None
    data = read_bounded(path / "image.png", MAX_BYTES)
    meta = json.loads(read_bounded(path / "receipt.json", 4096))
    if meta != receipt(edition, url, data):
        raise ValueError("PNG receipt does not match source, version, MIME, size or hash")
    return meta, data
